import asyncio
import json
import logging
import math
import re
import time
import uuid
from datetime import timedelta

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import WorldArrow, WorldBlockEdit, WorldConnection, WorldContainer, WorldDrop, WorldPlayer


ROOM_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
EMPTY_INVENTORY = [None] * 27
MAX_WORLD_COORDINATE = 1_000_000
WORLD_MIN_Y = -24
ITEM_PICKUP_RANGE = 5
CONNECTION_LEASE_SECONDS = 60
CONNECTION_RENEW_SECONDS = 15
logger = logging.getLogger(__name__)

# Keep these item type names in sync with the game's JavaScript.
ITEM_TYPES = {
    "log", "planks", "sticks", "stone", "dirt", "leaves",
    "wood_slab", "stone_slab", "wood_stairs", "stone_stairs",
    "wood_slanted_slab", "stone_slanted_slab",
    "coal", "iron_ore", "gold_ore", "crystal_ore",
    "iron_ingot", "gold_ingot", "crystal",
    "wood_pickaxe", "stone_pickaxe", "iron_pickaxe",
    "gold_pickaxe", "crystal_pickaxe",
    "wood_axe", "stone_axe", "iron_axe", "gold_axe", "crystal_axe",
    "door", "fence", "ladder", "chest", "furnace", "bow", "arrows",
    "copper_ore", "diamond_ore", "copper_pickaxe", "diamond_pickaxe",
    "torch", "water", "bucket", "water_bucket", "grass", "seeds",
    "sapling", "apple", "wheat", "bread", "crop", "flower_red", "flower_yellow",
    "flower_blue",
}
DROP_COLORS = {"sapling": "#4d9a3a", "apple": "#d83930"}
ITEM_TYPES.update(
    f"{tier}_{tool}"
    for tier in ("wood", "stone", "copper", "iron", "gold", "diamond")
    for tool in ("shovel", "sword")
)
ARMOR_PARTS = ("cap", "chestplate", "leggings", "boots")
ARMOR_TIERS = ("copper", "iron", "gold", "diamond")
ITEM_TYPES.update(f"{tier}_{part}" for tier in ARMOR_TIERS for part in ARMOR_PARTS)


def clean_vector(value):
    if not isinstance(value, list) or len(value) != 3:
        return None
    result = []
    for number in value:
        if (isinstance(number, bool) or not isinstance(number, (int, float))
                or not math.isfinite(number) or abs(number) > MAX_WORLD_COORDINATE):
            return None
        result.append(float(number))
    return result


def clean_arrow_id(value):
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        return None

LEGACY_TYPES_BY_COLOR = {
    "#76502e": "log",
    "#b9824a": "planks",
    "#c99355": "sticks",
    "#777b82": "stone",
    "#826344": "dirt",
    "#32853b": "leaves",
    "#d9ad55": "wood_pickaxe",
    "#98a4b5": "stone_pickaxe",
    "#bf8d43": "wood_axe",
    "#687b91": "stone_axe",
    "#9a6836": "door",
    "#a97843": "fence",
}


def clean_position(value):
    if not isinstance(value, dict):
        return None

    position = {}
    for name in ("x", "y", "z", "yaw", "pitch"):
        number = value.get(name)
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            return None
        if not math.isfinite(number):
            return None
        position[name] = max(-1_000_000.0, min(1_000_000.0, float(number)))

    if "held" in value:
        held = value["held"]
        if held is not None and (not isinstance(held, str) or held not in ITEM_TYPES):
            return None
        position["held"] = held
    if "posture" in value:
        posture = value["posture"]
        if not isinstance(posture, str) or posture not in ("stand", "crouch", "crawl"):
            return None
        position["posture"] = posture
    if "armor" in value:
        armor = value["armor"]
        if not isinstance(armor, list) or len(armor) != len(ARMOR_PARTS):
            return None
        for item, part in zip(armor, ARMOR_PARTS):
            if item is not None and (
                not isinstance(item, str)
                or item not in {f"{tier}_{part}" for tier in ARMOR_TIERS}
            ):
                return None
        position["armor"] = armor[:]
    return position


def clean_item(value):
    if value is None or not isinstance(value, dict):
        return None

    item_type = value.get("type")
    color = value.get("color")
    count = value.get("count")

    if not isinstance(item_type, str) or item_type not in ITEM_TYPES:
        return None
    if not isinstance(color, str) or not COLOR_PATTERN.fullmatch(color):
        return None
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 64:
        return None

    return {"type": item_type, "color": color.lower(), "count": count}


def clean_inventory(value):
    if not isinstance(value, list) or len(value) not in (27, 31):
        return None

    result = []

    for index, slot in enumerate(value):
        if slot is None:
            result.append(None)
            continue
        if not isinstance(slot, dict):
            return None

        item_type = slot.get("type")
        color = slot.get("color")

        # Support old saved inventory entries that did not include `type`.
        if item_type is None and isinstance(color, str):
            item_type = LEGACY_TYPES_BY_COLOR.get(color.lower())

        cleaned = clean_item({
            "type": item_type,
            "color": color,
            "count": slot.get("count"),
        })
        if cleaned is None:
            return None
        if index >= 27 and (
            cleaned["count"] != 1
            or cleaned["type"] not in {f"{tier}_{ARMOR_PARTS[index - 27]}" for tier in ARMOR_TIERS}
        ):
            return None
        result.append(cleaned)

    return result


def clean_container_data(kind, value):
    if not isinstance(value, dict) or not isinstance(value.get("slots"), list):
        return None

    slots = value["slots"]

    if kind == WorldContainer.CHEST:
        if len(slots) != 27:
            return None
        cleaned_slots = []
        for slot in slots:
            if slot is None:
                cleaned_slots.append(None)
                continue
            cleaned = clean_item(slot)
            if cleaned is None:
                return None
            cleaned_slots.append(cleaned)
        return {"slots": cleaned_slots}

    if kind == WorldContainer.FURNACE:
        if len(slots) != 3:
            return None
        cleaned_slots = []
        for slot in slots:
            if slot is None:
                cleaned_slots.append(None)
                continue
            cleaned = clean_item(slot)
            if cleaned is None:
                return None
            cleaned_slots.append(cleaned)

        burn_remaining = value.get("burn_remaining", 0)
        cook_progress = value.get("cook_progress", 0)

        for number in (burn_remaining, cook_progress):
            if (
                isinstance(number, bool)
                or not isinstance(number, (int, float))
                or not math.isfinite(number)
            ):
                return None

        return {
            "slots": cleaned_slots,
            "burn_remaining": max(0.0, min(3600.0, float(burn_remaining))),
            "cook_progress": max(0.0, min(1.0, float(cook_progress))),
        }

    return None

from asgiref.sync import sync_to_async

@sync_to_async
def get_name(user_id):
    from django.contrib.auth.models import User
    return User.objects.get(id=user_id).profile.name


class WorldConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        room = self.scope["url_route"]["kwargs"].get("room", "")

        if (
            not user
            or not user.is_authenticated
            or not ROOM_PATTERN.fullmatch(room)
        ):
            await self.close(code=4401)
            return

        self.user_id = user.pk
        self.room = room
        self.connection_token = uuid.uuid4()
        lease_started = time.monotonic()
        stale_players = await self.claim_connection()
        if stale_players is None:
            await self.accept()
            await self.send_json({"type": "connection_blocked"})
            await self.close(code=4409)
            return
        self.connection_claimed = True
        self.lease_deadline = lease_started + CONNECTION_LEASE_SECONDS
        self.lease_task = asyncio.create_task(self.renew_connection_loop())
        try:
            await self.start_connection(stale_players)
        except BaseException:
            try:
                await self.disconnect(1011)
            except Exception:
                logger.exception("Could not release game connection for user %s", self.user_id)
            raise

    async def start_connection(self, stale_players):
        for stale in stale_players:
            group = f"world_{stale['room']}"
            for arrow_id in stale["arrows"]:
                await self.channel_layer.group_send(group, {
                    "type": "room.message",
                    "message": {"type": "arrow_remove", "arrow_id": arrow_id},
                })
            await self.channel_layer.group_send(group, {
                "type": "room.message",
                "message": {"type": "player_left", "player_id": stale["player_id"]},
            })
        self.username = await get_name(self.user_id)
        self.room_group = f"world_{self.room}"
        self.last_position = None
        self.last_position_saved_at = None
        self.flying_arrows = set()

        state = await self.load_player_state()
        self.player_id = state["player_id"]
        self.last_position = state["position"]
        await self.clear_stale_arrows()

        await self.channel_layer.group_add(self.room_group, self.channel_name)
        await self.accept()

        await self.send_json({
            "type": "welcome",
            "player_id": self.player_id,
            "position": state["position"],
            "inventory": state["inventory"],
            "players": state["players"],
            "edits": await self.load_room_edits(),
            "containers": await self.load_room_containers(),
            "arrows": await self.load_landed_arrows(),
            "drops": await self.load_drops(),
        })

        if state["position"] is not None:
            await self.channel_layer.group_send(
                self.room_group,
                {
                    "type": "room.message",
                    "message": {
                        "type": "player_state",
                        "player_id": self.player_id,
                        "username": self.username,
                        "position": state["position"],
                    },
                },
            )

    async def disconnect(self, close_code):
        if not getattr(self, "connection_claimed", False):
            return

        self.lease_task.cancel()
        try:
            await self.lease_task
        except asyncio.CancelledError:
            pass
        released, arrows = await self.release_connection()
        self.connection_claimed = False
        if released and hasattr(self, "player_id") and hasattr(self, "room_group"):
            for arrow_id in arrows:
                await self.broadcast_arrow({"type": "arrow_remove", "arrow_id": arrow_id})
            await self.channel_layer.group_send(
                self.room_group,
                {
                    "type": "room.message",
                    "message": {
                        "type": "player_left",
                        "player_id": self.player_id,
                    },
                },
            )

        if hasattr(self, "room_group"):
            await self.channel_layer.group_discard(self.room_group, self.channel_name)

    async def renew_connection_loop(self):
        try:
            while True:
                await asyncio.sleep(CONNECTION_RENEW_SECONDS)
                started = time.monotonic()
                if started >= self.lease_deadline or not await self.renew_connection():
                    self.lease_deadline = 0
                    await self.close(code=4410)
                    return
                self.lease_deadline = started + CONNECTION_LEASE_SECONDS
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Could not renew game connection lease for user %s", self.user_id)
            self.lease_deadline = 0
            await self.close(code=1011)

    async def receive(self, text_data=None, bytes_data=None):
        if not await self.connection_is_active():
            return
        try:
            message = json.loads(text_data or "")
        except (json.JSONDecodeError, TypeError):
            return

        if not isinstance(message, dict):
            return

        message_type = message.get("type")
        if message_type == "position":
            await self.receive_position(message.get("position"))
        elif message_type == "inventory":
            await self.receive_inventory(message.get("inventory"))
        elif message_type == "world_edit":
            await self.receive_world_edit(message)
        elif message_type == "container_get":
            await self.receive_container_get(message)
        elif message_type == "container_update":
            await self.receive_container_update(message)
        elif message_type == "combat":
            await self.receive_combat(message)
        elif message_type == "push":
            await self.receive_push(message)
        elif message_type == "arrow_spawn":
            await self.receive_arrow_spawn(message)
        elif message_type == "arrow_land":
            await self.receive_arrow_land(message)
        elif message_type == "arrow_remove":
            await self.receive_arrow_remove(message)
        elif message_type == "arrow_pickup":
            await self.receive_arrow_pickup(message)
        elif message_type == "leaf_decay":
            await self.receive_leaf_decay(message)
        elif message_type == "drop_pickup":
            await self.receive_drop_pickup(message)

    async def receive_position(self, raw_position):
        position = clean_position(raw_position)
        if position is None:
            return

        self.last_position = position
        now = time.monotonic()

        if (
            self.last_position_saved_at is None
            or now - self.last_position_saved_at >= 1.0
        ):
            await self.save_position(position)
            self.last_position_saved_at = now

        await self.channel_layer.group_send(
            self.room_group,
            {
                "type": "room.message",
                "message": {
                    "type": "player_state",
                    "player_id": self.player_id,
                    "username": self.username,
                    "position": position,
                },
            },
        )

    async def receive_inventory(self, raw_inventory):
        inventory = clean_inventory(raw_inventory)
        if inventory is None:
            return

        await self.save_inventory(inventory)
        await self.send_json({"type": "inventory_saved"})

    async def receive_world_edit(self, message):
        coordinates = self.clean_coordinates(message)
        if coordinates is None:
            return

        color = message.get("color")
        if color is not None and (
            not isinstance(color, str)
            or not COLOR_PATTERN.fullmatch(color)
        ):
            return

        x, y, z = coordinates
        if y <= WORLD_MIN_Y:
            return
        edit = {
            "x": x,
            "y": y,
            "z": z,
            "color": color.lower() if isinstance(color, str) else None,
        }

        await self.persist_world_edit(edit)
        await self.channel_layer.group_send(
            self.room_group,
            {
                "type": "room.message",
                "message": {"type": "world_edit", "edit": edit},
            },
        )

    async def receive_combat(self, message):
        target = clean_arrow_id(message.get("target_id"))
        damage = message.get("damage")
        knockback = self.clean_horizontal_impulse(message.get("knockback"), 8)
        if (target is None or target == self.player_id or
                isinstance(damage, bool) or not isinstance(damage, (int, float)) or
                not math.isfinite(damage) or not 0 < damage <= 20 or
                ("knockback" in message and knockback is None) or
                not await self.player_is_online(target)):
            return
        event = {
            "type": "targeted.damage", "target_id": target, "amount": damage,
        }
        if knockback is not None:
            event["knockback"] = knockback
        await self.channel_layer.group_send(self.room_group, event)

    async def targeted_damage(self, event):
        if not await self.connection_is_active():
            return
        if self.player_id == event["target_id"]:
            message = {"type": "damage", "amount": event["amount"]}
            if "knockback" in event:
                message["knockback"] = event["knockback"]
            await self.send_json(message)

    @staticmethod
    def clean_horizontal_impulse(value, maximum):
        if (not isinstance(value, list) or len(value) != 2 or
                any(isinstance(n, bool) or not isinstance(n, (int, float)) or
                    abs(n) > maximum or not math.isfinite(n) for n in value) or
                math.hypot(*value) > maximum):
            return None
        return [float(n) for n in value]

    async def receive_push(self, message):
        target = clean_arrow_id(message.get("target_id"))
        displacement = self.clean_horizontal_impulse(message.get("displacement"), 0.35)
        if (target is None or target == self.player_id or displacement is None or
                not await self.player_is_online(target)):
            return
        await self.channel_layer.group_send(self.room_group, {
            "type": "targeted.push", "target_id": target, "source_id": self.player_id,
            "displacement": displacement,
        })

    async def targeted_push(self, event):
        if await self.connection_is_active() and self.player_id == event["target_id"]:
            await self.send_json({
                "type": "push", "source_id": event["source_id"],
                "displacement": event["displacement"],
            })

    async def broadcast_arrow(self, message):
        await self.channel_layer.group_send(self.room_group, {
            "type": "room.message", "message": message,
        })

    async def receive_arrow_spawn(self, message):
        arrow_id = clean_arrow_id(message.get("arrow_id"))
        position = clean_vector(message.get("position"))
        direction = clean_vector(message.get("direction"))
        if (arrow_id is None or position is None or direction is None or
                not 0.99 <= math.hypot(*direction) <= 1.01):
            return
        if not await self.create_arrow(arrow_id, position, direction):
            return
        self.flying_arrows.add(arrow_id)
        await self.broadcast_arrow({
            "type": "arrow_spawn", "arrow_id": arrow_id, "owner_id": self.player_id,
            "position": position, "direction": direction,
        })

    async def receive_arrow_land(self, message):
        arrow_id = clean_arrow_id(message.get("arrow_id"))
        position = clean_vector(message.get("position"))
        direction = clean_vector(message.get("direction"))
        if (arrow_id is None or position is None or direction is None or
                not 0.99 <= math.hypot(*direction) <= 1.01):
            return
        if await self.land_arrow(arrow_id, position, direction):
            self.flying_arrows.discard(arrow_id)
            await self.broadcast_arrow({
                "type": "arrow_land", "arrow_id": arrow_id,
                "position": position, "direction": direction,
            })

    async def receive_arrow_remove(self, message):
        arrow_id = clean_arrow_id(message.get("arrow_id"))
        if arrow_id and await self.remove_flying_arrow(arrow_id):
            self.flying_arrows.discard(arrow_id)
            await self.broadcast_arrow({"type": "arrow_remove", "arrow_id": arrow_id})

    async def receive_arrow_pickup(self, message):
        arrow_id = clean_arrow_id(message.get("arrow_id"))
        if arrow_id is None:
            return
        inventory = await self.pick_up_arrow(arrow_id)
        if inventory is None:
            await self.send_json({"type": "arrow_pickup_failed", "arrow_id": arrow_id})
            return
        await self.send_json({"type": "arrow_picked_up", "arrow_id": arrow_id,
                              "inventory": inventory})
        await self.broadcast_arrow({"type": "arrow_remove", "arrow_id": arrow_id})

    async def receive_leaf_decay(self, message):
        coordinates = self.clean_coordinates(message)
        position = clean_vector(message.get("position"))
        item_type = message.get("item_type")
        if (coordinates is None or coordinates[1] <= WORLD_MIN_Y or
                position is None or item_type not in (*DROP_COLORS, None) or
                abs(position[0] - (coordinates[0] + 0.5)) > 0.01 or
                abs(position[2] - (coordinates[2] + 0.5)) > 0.01 or
                not WORLD_MIN_Y <= position[1] <= coordinates[1] + 1):
            return
        result = await self.decay_leaf(*coordinates, item_type, position)
        if result is None:
            await self.send_json({"type": "leaf_decay_failed", "x": coordinates[0],
                                  "y": coordinates[1], "z": coordinates[2],
                                  "edit": await self.load_world_edit(*coordinates)})
            return
        await self.broadcast_arrow({"type": "leaf_decayed", "edit": {
            "x": coordinates[0], "y": coordinates[1], "z": coordinates[2], "color": None,
        }, "drop": result})

    async def receive_drop_pickup(self, message):
        drop_id = clean_arrow_id(message.get("drop_id"))
        if drop_id is None:
            return
        result = await self.pick_up_drop(drop_id)
        if result is None:
            await self.send_json({"type": "drop_pickup_failed", "drop_id": drop_id})
            return
        await self.send_json({"type": "drop_picked_up", "drop_id": drop_id,
                              "inventory": result})
        await self.broadcast_arrow({"type": "drop_remove", "drop_id": drop_id})

    async def receive_container_get(self, message):
        coordinates = self.clean_coordinates(message)
        if coordinates is None:
            return

        x, y, z = coordinates
        container = await self.load_container(x, y, z)

        await self.send_json({
            "type": "container_state",
            "x": x,
            "y": y,
            "z": z,
            "container": container,
        })

    async def receive_container_update(self, message):
        coordinates = self.clean_coordinates(message)
        if coordinates is None:
            return

        kind = message.get("kind")
        if kind not in {WorldContainer.CHEST, WorldContainer.FURNACE}:
            return

        data = clean_container_data(kind, message.get("data"))
        if data is None:
            return

        x, y, z = coordinates
        container = {
            "x": x,
            "y": y,
            "z": z,
            "kind": kind,
            "data": data,
        }

        await self.save_container(x, y, z, kind, data)
        await self.channel_layer.group_send(
            self.room_group,
            {
                "type": "room.message",
                "message": {
                    "type": "container_state",
                    "container": container,
                },
            },
        )

    @staticmethod
    def clean_coordinates(message):
        coordinates = []
        for name in ("x", "y", "z"):
            value = message.get(name)
            if isinstance(value, bool) or not isinstance(value, int):
                return None
            if abs(value) > MAX_WORLD_COORDINATE:
                return None
            coordinates.append(value)
        return tuple(coordinates)

    async def room_message(self, event):
        if not await self.connection_is_active():
            return
        await self.send_json(event["message"])

    async def connection_is_active(self):
        if not getattr(self, "connection_claimed", False) or time.monotonic() >= self.lease_deadline:
            await self.close(code=4410)
            return False
        return True

    async def send_json(self, data):
        await self.send(text_data=json.dumps(data))

    @database_sync_to_async
    def claim_connection(self):
        WorldConnection.objects.get_or_create(user_id=self.user_id)
        with transaction.atomic():
            now = timezone.now()
            claimed = WorldConnection.objects.filter(user_id=self.user_id).filter(
                Q(token__isnull=True) | Q(expires_at__lte=now),
            ).update(token=self.connection_token,
                     expires_at=now + timedelta(seconds=CONNECTION_LEASE_SECONDS))
            if not claimed:
                return None
            stale_players = []
            for player in WorldPlayer.objects.filter(user_id=self.user_id, is_online=True):
                arrows = WorldArrow.objects.filter(
                    room=player.room, owner_id=player.player_id, landed=False,
                )
                arrow_ids = [str(arrow_id) for arrow_id in arrows.values_list("arrow_id", flat=True)]
                arrows.delete()
                stale_players.append({
                    "room": player.room, "player_id": str(player.player_id), "arrows": arrow_ids,
                })
            WorldPlayer.objects.filter(user_id=self.user_id, is_online=True).update(
                is_online=False, updated_at=now,
            )
            return stale_players

    @database_sync_to_async
    def renew_connection(self):
        now = timezone.now()
        return bool(WorldConnection.objects.filter(
            user_id=self.user_id, token=self.connection_token, expires_at__gt=now,
        ).update(expires_at=now + timedelta(seconds=CONNECTION_LEASE_SECONDS)))

    @database_sync_to_async
    def release_connection(self):
        with transaction.atomic():
            connection = WorldConnection.objects.select_for_update().filter(
                user_id=self.user_id, token=self.connection_token,
            ).first()
            if connection is None:
                return False, []
            arrows = []
            if hasattr(self, "player_id"):
                arrows = list(WorldArrow.objects.filter(
                    room=self.room, owner_id=self.player_id, landed=False,
                ).values_list("arrow_id", flat=True))
                WorldArrow.objects.filter(
                    room=self.room, owner_id=self.player_id, landed=False,
                ).delete()
                updates = {"is_online": False, "updated_at": timezone.now()}
                if self.last_position is not None:
                    updates["position"] = self.last_position
                WorldPlayer.objects.filter(user_id=self.user_id, room=self.room).update(**updates)
            connection.token = None
            connection.expires_at = None
            connection.save(update_fields=("token", "expires_at"))
            return True, [str(arrow) for arrow in arrows]

    @database_sync_to_async
    def player_is_online(self, player_id):
        return WorldPlayer.objects.filter(
            room=self.room, player_id=player_id, is_online=True,
        ).exists()

    @database_sync_to_async
    def clear_stale_arrows(self):
        WorldArrow.objects.filter(
            room=self.room, owner_id=self.player_id, landed=False,
        ).delete()

    @database_sync_to_async
    def create_arrow(self, arrow_id, position, direction):
        _, created = WorldArrow.objects.get_or_create(
            arrow_id=arrow_id,
            defaults={"room": self.room, "owner_id": self.player_id,
                      "position": position, "direction": direction},
        )
        return created

    @database_sync_to_async
    def land_arrow(self, arrow_id, position, direction):
        return bool(WorldArrow.objects.filter(
            arrow_id=arrow_id, room=self.room, owner_id=self.player_id, landed=False,
        ).update(position=position, direction=direction, landed=True, updated_at=timezone.now()))

    @database_sync_to_async
    def remove_flying_arrow(self, arrow_id):
        deleted, _ = WorldArrow.objects.filter(
            arrow_id=arrow_id, room=self.room, owner_id=self.player_id, landed=False,
        ).delete()
        return deleted > 0

    @database_sync_to_async
    def load_landed_arrows(self):
        return [
            {"arrow_id": str(row["arrow_id"]), "position": row["position"],
             "direction": row["direction"]}
            for row in WorldArrow.objects.filter(room=self.room, landed=True)
            .values("arrow_id", "position", "direction")
        ]

    @database_sync_to_async
    def pick_up_arrow(self, arrow_id):
        with transaction.atomic():
            arrow = WorldArrow.objects.select_for_update().filter(
                arrow_id=arrow_id, room=self.room, landed=True,
            ).first()
            if arrow is None or self.last_position is None:
                return None
            position = self.last_position
            if math.dist(arrow.position, [position["x"], position["y"] + 0.85, position["z"]]) > ITEM_PICKUP_RANGE:
                return None
            player = WorldPlayer.objects.select_for_update().filter(
                user_id=self.user_id, room=self.room,
            ).first()
            if player is None:
                return None
            inventory = clean_inventory(player.inventory)
            if inventory is None:
                return None
            slot = next((item for item in inventory[:27]
                         if item and item["type"] == "arrows" and item["count"] < 64), None)
            if slot is None:
                index = next((i for i, item in enumerate(inventory[:27]) if item is None), None)
                if index is None:
                    return None
                inventory[index] = {"type": "arrows", "color": "#d5d5d5", "count": 1}
            else:
                slot["count"] += 1
            player.inventory = inventory
            player.save(update_fields=("inventory", "updated_at"))
            arrow.delete()
            return inventory

    @database_sync_to_async
    def load_drops(self):
        return [
            {"drop_id": str(row["drop_id"]), "item_type": row["item_type"],
             "position": row["position"]}
            for row in WorldDrop.objects.filter(room=self.room)
            .values("drop_id", "item_type", "position")
        ]

    @database_sync_to_async
    def decay_leaf(self, x, y, z, item_type, position):
        with transaction.atomic():
            edit, _ = WorldBlockEdit.objects.get_or_create(
                room=self.room, x=x, y=y, z=z,
                defaults={"color": "#32853b", "is_removed": False},
            )
            claimed = WorldBlockEdit.objects.filter(
                pk=edit.pk, is_removed=False, color="#32853b",
            ).update(color=None, is_removed=True, updated_at=timezone.now())
            if not claimed:
                return None
            if item_type is None:
                return {}
            drop = WorldDrop.objects.create(
                room=self.room, item_type=item_type, position=position,
            )
            return {"drop_id": str(drop.drop_id), "item_type": item_type,
                    "position": position}

    @database_sync_to_async
    def load_world_edit(self, x, y, z):
        edit = WorldBlockEdit.objects.filter(room=self.room, x=x, y=y, z=z).first()
        if edit is None:
            return None
        return {"x": x, "y": y, "z": z, "color": None if edit.is_removed else edit.color}

    @database_sync_to_async
    def pick_up_drop(self, drop_id):
        with transaction.atomic():
            drop = WorldDrop.objects.select_for_update().filter(
                drop_id=drop_id, room=self.room,
            ).first()
            if drop is None or self.last_position is None or drop.item_type not in DROP_COLORS:
                return None
            pos = self.last_position
            if math.dist(drop.position, [pos["x"], pos["y"] + 0.85, pos["z"]]) > ITEM_PICKUP_RANGE:
                return None
            player = WorldPlayer.objects.select_for_update().filter(
                user_id=self.user_id, room=self.room,
            ).first()
            if player is None:
                return None
            inventory = clean_inventory(player.inventory)
            if inventory is None:
                return None
            slot = next((item for item in inventory[:27] if item and
                         item["type"] == drop.item_type and item["count"] < 64), None)
            if slot is None:
                index = next((i for i, item in enumerate(inventory[:27]) if item is None), None)
                if index is None:
                    return None
                inventory[index] = {"type": drop.item_type, "color": DROP_COLORS[drop.item_type],
                                    "count": 1}
            else:
                slot["count"] += 1
            player.inventory = inventory
            player.save(update_fields=("inventory", "updated_at"))
            drop.delete()
            return inventory

    @database_sync_to_async
    def load_player_state(self):
        with transaction.atomic():
            player, created = WorldPlayer.objects.get_or_create(
                user_id=self.user_id,
                room=self.room,
            )
            player.is_online = True
            player.save(update_fields=("is_online", "updated_at"))

            others = list(
                WorldPlayer.objects.filter(room=self.room, is_online=True)
                .exclude(pk=player.pk)
                .values("player_id", "position", "user__profile__name")
            )

            position = None if created else clean_position(player.position)
            inventory = clean_inventory(player.inventory)

            return {
                "player_id": str(player.player_id),
                "position": position,
                "inventory": inventory if inventory is not None else EMPTY_INVENTORY,
                "players": [
                    {"id": str(row["player_id"]), "position": row["position"],
                     "username": row["user__profile__name"]}
                    for row in others
                ],
            }

    @database_sync_to_async
    def save_position(self, position):
        WorldPlayer.objects.filter(
            user_id=self.user_id,
            room=self.room,
        ).update(position=position, updated_at=timezone.now())

    @database_sync_to_async
    def save_inventory(self, inventory):
        WorldPlayer.objects.filter(
            user_id=self.user_id,
            room=self.room,
        ).update(inventory=inventory, updated_at=timezone.now())

    @database_sync_to_async
    def load_room_edits(self):
        rows = WorldBlockEdit.objects.filter(room=self.room).values(
            "x", "y", "z", "color", "is_removed"
        )
        return [
            {
                "x": row["x"],
                "y": row["y"],
                "z": row["z"],
                "color": None if row["is_removed"] else row["color"],
            }
            for row in rows
        ]

    @database_sync_to_async
    def persist_world_edit(self, edit):
        removed = edit["color"] is None
        WorldBlockEdit.objects.update_or_create(
            room=self.room,
            x=edit["x"],
            y=edit["y"],
            z=edit["z"],
            defaults={
                "color": None if removed else edit["color"],
                "is_removed": removed,
            },
        )

    @database_sync_to_async
    def load_room_containers(self):
        result = []
        for row in WorldContainer.objects.filter(room=self.room).iterator():
            data = clean_container_data(row.kind, row.data)
            if data is None:
                continue
            result.append({
                "x": row.x,
                "y": row.y,
                "z": row.z,
                "kind": row.kind,
                "data": data,
            })
        return result

    @database_sync_to_async
    def load_container(self, x, y, z):
        row = WorldContainer.objects.filter(
            room=self.room,
            x=x,
            y=y,
            z=z,
        ).first()
        if row is None:
            return None

        data = clean_container_data(row.kind, row.data)
        if data is None:
            return None

        return {
            "x": row.x,
            "y": row.y,
            "z": row.z,
            "kind": row.kind,
            "data": data,
        }

    @database_sync_to_async
    def save_container(self, x, y, z, kind, data):
        with transaction.atomic():
            WorldContainer.objects.update_or_create(
                room=self.room,
                x=x,
                y=y,
                z=z,
                defaults={
                    "kind": kind,
                    "data": data,
                    "updated_at": timezone.now(),
                },
            )
