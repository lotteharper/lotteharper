import asyncio
from django.conf import settings
import traceback
from langdetect import detect, detect_langs
from googletrans import Translator
from translate.languages import SELECTOR_LANGUAGES

MAX_TRANS = 5000
TRANSLATION_CACHE_TIMEOUT = 60*60*24*30*12
SIMULTANEOUS_THREADS = 100
SEPARATOR = "\n|||TRANS|||\n"

def batch_strings(strings: list[str]) -> str:
    return SEPARATOR.join(strings)

def unbatch_strings(batched: str) -> list[str]:
    return [""] if batched == "" else batched.split(SEPARATOR)

def split_text_by_length(text, max_len=MAX_TRANS):
    words = text.split()
    parts = []
    curr_part = []
    for word in words:
        tentative = ' '.join(curr_part + [word]) if curr_part else word
        if len(tentative) > max_len:
            # Finish current part and start a new one with current word
            if curr_part:
                parts.append(' '.join(curr_part))
            curr_part = [word]
        else:
            curr_part.append(word)
    if curr_part:
        parts.append(' '.join(curr_part))
    return parts

import asyncio
from googletrans import Translator

def trans(src, target, segments):
    return segments # override
    content = ','.join(segments)
    import hashlib
    from django.core.cache import cache
    global TRANSLATION_CACHE_TIMEOUT
    global SEPERATOR
    hash_object = hashlib.md5(content.encode('utf-8'))
    src_hash = hash_object.hexdigest()
    cache_key = f"translation:{src}:{target}:{src_hash}"
    db_key = f"{src}:{target}:{src_hash}"
    translation = cache.get(cache_key)
    if translation is not None:
        return translation.split(SEPARATOR)

    results = [None] * len(segments)

    def thread(target, src, to_trans, count, results):
        try:
            if to_trans != None and to_trans != '':
                translator = Translator()
                translated = translator.translate(to_trans, src=src, dest=target)
                results[count] = translated.text
        except:
            print(traceback.format_exc())
            pass
    threads = []
    from threading import Thread
    for count, segment in enumerate(segments):
        t = Thread(target=thread, args=(target,src,segment,count,results))
        t.start()
        threads.append(t)
    for thread in threads:
        thread.join()
    cache.set(cache_key, SEPARATOR.join(results), timeout=TRANSLATION_CACHE_TIMEOUT)
    return results


def translate(request, content, target=None, src=None):
    return content # override
    import time
    import hashlib
    from django.core.cache import cache
    global MAX_TRANS
#    from django.core.cache import caches
    global TRANSLATION_CACHE_TIMEOUT
#    cache = caches['translation_cache']
    if not content: return content
    hash_object = hashlib.md5(content.encode('utf-8'))
    src_hash = hash_object.hexdigest()
    cache_key = f"translation:{src}:{target}:{src_hash}"
    db_key = f"{src}:{target}:{src_hash}"
    if (not content) or content == '' or content == None or (src != None and target != None and target == src): return content
    translation = cache.get(cache_key)
    if translation is not None:
        return translation
    lang = src
    if not src:
        lang = settings.DEFAULT_LANG
#        try:
#            lang = detect(content)
#            langs = detect_langs(content)
#            for item in langs:
#                if item.lang.startswith(settings.DEFAULT_LANG):
#                    lang = settings.DEFAULT_LANG
#                    break
#        except: lang = settings.DEFAULT_LANG
    lang_code = None
    if target:
        lang_code = target
    elif request != None:
        if request and ((request.user.is_authenticated and request.user.profile.preferred_language) or hasattr(request, 'LANGUAGE_CODE')) and not request.GET.get('lang', False):
            lang_code = (request.user.profile.preferred_language if hasattr(request, 'user') and hasattr(request.user, 'profile') and request.user.is_authenticated and request.user.profile.preferred_language else request.LANGUAGE_CODE if not request.GET.get('lang', None) else request.GET.get('lang')) if request != None else settings.DEFAULT_LANG
        else:
            lang_code = (settings.DEFAULT_LANG if (not request) or not request.GET.get('lang', None) else request.GET.get('lang')) if request != None else settings.DEFAULT_LANG
    lang_code = str(lang_code)
    if not lang: lang = settings.DEFAULT_LANG
    if target:
        lang_code = target
    lang_code = lang_code.lower()
    if str(lang_code).startswith(str(lang)) or str(lang_code) == str(lang) or str(lang_code) == src:
        return content
    if (not content) or content == '' or content == None or (src != None and target != None and target == src): return content
    if (not content) or content == '' or content == None or (lang != None and lang_code != None and lang_code == lang): return content
    if not lang_code: return content
    if not src: src = settings.DEFAULT_LANG
    if not lang_code in SELECTOR_LANGUAGES.keys():
        from django.contrib import messages
        if request and 'lang' in list(request.GET.keys()): messages.warning(request, 'You have selected a language not yet available for translation. Please change the "lang=" parameter in the URL to a valid two character language code for Google Translate API such as "en", "es" or "de", or <a href="/" title="Return home and clear the lang parameter for now">click here to return home</a>.')
        return content
    translation = cache.get(cache_key)
    if translation is not None:
        return translation
    from .models import CachedTranslation
    transla = CachedTranslation.objects.filter(src_hash=db_key).order_by('timestamp').first()
    if transla: return transla.dest_content
    text = ''
    pronunciation = ''
    content = content.replace('\n', '<br/>')
    content_fragments = split_text_by_length(content, max_len=MAX_TRANS)
    result_arr = trans(src, target, content_fragments)
    result_text = ''
    pronunciation_text = ''
    for x in range(len(result_arr)):
        text = result_arr[x]
        if text:
            if len(result_text) > 0 and result_text[-1:] != ' ': result_text = result_text + ' '
            result_text = result_text + text
    text = result_text.replace('<br/>', '\n')
    pronunciation = pronunciation_text
    if len(text) > 0:
        try:
            CachedTranslation.objects.get_or_create(src_content=content, dest_content=text, src=lang, dest=lang_code, pronunciation=pronunciation, src_hash=db_key)
        except: pass
    else: return content
    cache.set(cache_key, text, timeout=TRANSLATION_CACHE_TIMEOUT)
    return text

def translate_html(request, html, target=None, src=None):
    return html # override
    import asyncio
    import hashlib
    import traceback
    from bs4 import BeautifulSoup
    from django.conf import settings
    from django.core.cache import cache
    from django.utils.html import strip_tags
    from langdetect import detect, detect_langs
    from googletrans import Translator
    from .models import CachedTranslation

    if not html:
        return html

    if strip_tags(html) == html:
        return translate(request, html, target=target, src=src)

    hash_object = hashlib.md5(html.encode("utf-8"))
    src_hash = hash_object.hexdigest()
    cache_key = f"translation:{src}:{target}:{src_hash}"
    db_key = f"{src}:{target}:{src_hash}"

    translation = cache.get(cache_key)
    if translation is not None:
        return translation

    if target is None and request and not (
        request.GET.get("lang", None)
        or (
            hasattr(request, "user")
            and hasattr(request.user, "profile")
            and request.user.is_authenticated
            and request.user.profile.preferred_language
        )
    ):
        target = request.LANGUAGE_CODE
    elif target is None and request and (
        (not request.GET.get("lang", None))
        and (
            hasattr(request, "user")
            and hasattr(request.user, "profile")
            and request.user.is_authenticated
            and request.user.profile.preferred_language
        )
    ):
        target = request.user.profile.preferred_language
    elif target is None and request and request.GET.get("lang", None):
        target = request.GET.get("lang", None)
    elif not target:
        target = settings.DEFAULT_LANG

    if src and target and target.lower() == src.lower():
        return html

    translation = cache.get(cache_key)
    if translation is not None:
        return translation

    transla = CachedTranslation.objects.filter(src_hash=db_key).order_by("timestamp").first()
    if transla:
        return transla.dest_content

    soup = BeautifulSoup(html, "html.parser")

    # If this is effectively plain text / tiny HTML, use plain translate and return.
    if len(soup.find_all()) <= 1:
        translation = translate(request, html, target=target, src=src)
        cache.set(cache_key, translation, timeout=TRANSLATION_CACHE_TIMEOUT)
        return translation

    def make_batches(strings, max_len=MAX_TRANS):
        batches = []
        current_batch = []
        current_len = 0

        for s in strings:
           if len(s) > max_len:
              split = split_text_by_length(s, max_len=max_len)
              batches += split
           else:
              batches += [s]
        return batches

    extracted = []

    # Extract text nodes
    for tag in soup.find_all(string=True):
        if tag.parent.name not in ["script", "style", "pre", "code"] and tag.string:
            extracted.append(strip_tags(str(tag.string)))
        elif tag.parent.name in ["pre", "code"] and tag.string:
            for line in tag.string.split("\n"):
                if len(line.rsplit("#", 1)) > 1:
                    extracted.append(line.rsplit("#", 1)[1].strip())

    # Extract attributes
    for tag in soup.find_all("a"):
        if "title" in tag.attrs:
            extracted.append(tag["title"])

    for tag in soup.find_all("img"):
        if "alt" in tag.attrs:
            extracted.append(tag["alt"])

    if not extracted:
        return html

    if not src:
        src = settings.DEFAULT_LANG
        try:
            probe = next((x for x in extracted if x and x.strip()), None)
            if probe:
                src = detect(probe)
                langs = detect_langs(probe)
                for item in langs:
                    if item.lang.startswith(settings.DEFAULT_LANG):
                        src = settings.DEFAULT_LANG
                        break
        except Exception:
            src = settings.DEFAULT_LANG

    if target and src and target.lower() == src.lower():
        return html

    async def translate_fragments(fragments, src, dest, concurrency=10):
        sem = asyncio.Semaphore(concurrency)
        async with Translator() as translator:
            async def one(i, text):
                async with sem:
                    result = translate(request, text, target=dest, src=src) #await translator.translate(text, src=src, dest=dest)
                    return i, result

            tasks = [one(i, text) for i, text in enumerate(fragments)]
            results = await asyncio.gather(*tasks, return_exceptions=True)
        return results

    batches = make_batches(extracted, max_len=4000)
    batched_payloads = [batch for batch in batches]

    translated_results = trans(src, target, batched_payloads)

    translated_parts = []
    for item in translated_results:
        if isinstance(item, Exception):
            print(traceback.format_exc())
            # Preserve alignment with placeholders
            translated_parts.extend([""] * len(batches[len(translated_parts) if False else 0]))
        else:
            translated_text = item
            translated_parts.extend(unbatch_strings(translated_text))

    # Keep exact alignment with extracted items
    if len(translated_parts) < len(extracted):
        translated_parts.extend([""] * (len(extracted) - len(translated_parts)))
    elif len(translated_parts) > len(extracted):
        translated_parts = translated_parts[:len(extracted)]

    count = 0

    for tag in soup.find_all(string=True):
        if tag.parent.name not in ["script", "style", "pre", "code"] and tag.string:
            replacement = translated_parts[count] if count < len(translated_parts) else ""
            tag.string.replace_with(replacement)
            count += 1
        elif tag.parent.name in ["pre", "code"] and tag.string:
            lines = []
            for line in tag.string.split("\n"):
                if len(line.rsplit("#", 1)) > 1:
                    code_part, comment_part = line.rsplit("#", 1)
                    translated = translated_parts[count] if count < len(translated_parts) else ""
                    lines.append(f"{code_part}# {translated}".rstrip())
                    count += 1
                else:
                    lines.append(line)
            try:
                tag.string.replace_with("\n".join(lines))
            except Exception:
                pass

    for tag in soup.find_all("a"):
        if "title" in tag.attrs:
            tag["title"] = translated_parts[count] if count < len(translated_parts) else ""
            count += 1

    for tag in soup.find_all("img"):
        if "alt" in tag.attrs:
            tag["alt"] = translated_parts[count] if count < len(translated_parts) else ""
            count += 1

    result = (
        str(soup)
        .replace("“", '"')
        .replace("”", '"')
        .replace("‘", "'")
        .replace("’", "'")
    )

    if result:
        try:
            CachedTranslation.objects.get_or_create(
                src_content=html,
                src_hash=db_key,
                dest_content=result,
                src=src,
                dest=target,
            )
        except Exception:
            pass

    cache.set(cache_key, result, timeout=TRANSLATION_CACHE_TIMEOUT)
    return result

def batch_strings(strings: list[str]) -> str:
    return SEPARATOR.join(strings)


def unbatch_strings(batched: str) -> list[str]:
    return [""] if batched == "" else batched.split(SEPARATOR)


def make_batches(strings, max_len=MAX_TRANS):
    batches = []
    current_batch = []
    current_len = 0

    for s in strings:
       if len(s) > max_len:
          split = split_text_by_length(s, max_len=max_len)
          batches += split
       else:
          batches += [s]
    return batches


def translate_multiple(request, split, target=None, src=None):
    return split
    from .models import CachedTranslation
    from feed.middleware import get_current_request
    import ast

    if not split:
        return []

    from django.core.cache import cache
    import hashlib
    hash_object = hashlib.md5(str(split).encode("utf-8"))
    src_hash = hash_object.hexdigest()
    cache_key = f"translation:{src}:{target}:{src_hash}"
    db_key = f"{src}:{target}:{src_hash}"

    if target == src:
        return split

    translation = cache.get(cache_key)
    if translation is not None:
        return ast.literal_eval(translation)

    trans = CachedTranslation.objects.filter(src_hash=db_key).order_by("timestamp").first()
    if trans:
        return ast.literal_eval(trans.dest_content)

    if not request:
        request = get_current_request()

    if not target:
        target = (
            request.user.profile.preferred_language
            if hasattr(request, "user")
            and hasattr(request.user, "profile")
            and not request.GET.get("lang", False)
            else request.LANGUAGE_CODE
            if request and not request.GET.get("lang")
            else request.GET.get("lang")
            if request and request.GET.get("lang", None)
            else settings.DEFAULT_LANG
        )

    if not src:
        src = settings.DEFAULT_LANG

    batches = make_batches(split, max_len=MAX_TRANS)
    batched_payloads = [batch for batch in batches]

    results = trans(src, target, batched_payloads)

    translated_batches = []
    for item in results:
        if isinstance(item, Exception):
            translated_batches.append("")
        else:
            translated_text = item
            translated_batches.append(translated_text)

    result_arr = []
    for translated_batch in translated_batches:
        result_arr.extend(unbatch_strings(translated_batch))

    if result_arr:
        try:
            CachedTranslation.objects.get_or_create(
                src_content=str(split),
                src_hash=db_key,
                dest_content=str(result_arr),
                src=src,
                dest=target,
            )
        except Exception:
            pass

    cache.set(cache_key, str(result_arr), timeout=TRANSLATION_CACHE_TIMEOUT)
    return result_arr
