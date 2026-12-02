from django.conf import settings
from django.utils.deprecation import MiddlewareMixin
from security.apis import get_client_ip
from threading import local
from django.shortcuts import redirect
from django.urls import reverse
from users.models import Profile
_user = local()


class CurrentUserMiddleware(MiddlewareMixin):
    def process_request(self, request):
        _user.value = request.user


def get_current_user():
    try:
        return _user.value if _user.value.is_authenticated else None
    except AttributeError:
        return None

def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip

def get_timezone(ip):
    url = 'http://ip-api.com/json/' + ip
    req = urllib.request.Request(url)
    out = urllib.request.urlopen(req).read()
    o = json.loads(out)
    return o['timezone']

redirect_paths = ['accounts/login', 'accounts/tfa', 'verify', 'face', 'barcode', 'survey', 'pay']

def redirect_path(path):
#    if path == '/': return False
    for p in redirect_paths:
       if path.startswith('/{}'.format(p)):
           return False
    return True

from lotteh.celery import async_user_tasks

translation_servers = {}

def simple_middleware(get_response):
    # One-time configuration and initialization.
    def middleware(request):
        response = None
        if any(x in request.path for x in ["favicon.ico", "jsi18n", "static", "serviceworker.js", "site.webmanifest", "ads.txt", "robots.txt", "security/modal", "remote/generate", ".well-known/cryptapi-verification.txt"]):
            response = get_response(request)
            return response
        try:
            user = request.user
            if user.is_authenticated and not user.is_active:
                from django.contrib.auth import logout
                logout(request)
            if not request.session.session_key:
                request.session.save()
            next = request.GET.get('next', False)
            if (next == '/accounts/logout/'):
                request.GET._mutable = True
                request.GET.pop('next')
                qs = ''
                for key, value in request.GET.items():
                    qs = qs + '{}={}&'.format(key, value)
                from django.http import HttpResponseRedirect
                return HttpResponseRedirect(request.path + '?' + qs)
            ip = get_client_ip(request)
            async_user_tasks.delay(user.is_authenticated, user.id if user.is_authenticated else None, ip, request.LANGUAGE_CODE)
            if user.is_authenticated:
                pr = Profile.objects.values('id', 'enable_two_factor_authentication', 'vendor').get(user=user)
                from types import SimpleNamespace
                profile = SimpleNamespace(**pr)
                if (profile.enable_two_factor_authentication or profile.vendor) and not request.path.startswith('/accounts/tfa/') and not request.path.startswith('/accounts/logout/') and not request.path.startswith("/face/") and not request.path.startswith("/verify/"):
                    pr = Profile.objects.values('phone_number').get(id=profile.id)
                    from types import SimpleNamespace
                    profile = SimpleNamespace(**pr)
                    if not profile.phone_number or len(profile.phone_number) < 11:
                        from django.http import HttpResponseRedirect
                        from django.urls import reverse
                        return HttpResponseRedirect(reverse('users:tfa_onboarding'))
            response = get_response(request)
            if request.COOKIES.get('user_signup', False):
                request.user_signup = True
            if request.path != '/verify/age/' and request.COOKIES.get('push_cookie'):
                request.has_push_cookie = True
            if request.path != '/verify/age/' and not request.COOKIES.get('push_cookie'):
                import datetime
                max_age = settings.PUSH_COOKIE_EXPIRATION_HOURS * 60 * 60
                expires = datetime.datetime.strftime(
                    datetime.datetime.utcnow() + datetime.timedelta(seconds=max_age),
                    "%a, %d-%b-%Y %H:%M:%S GMT",
                )
                response.set_cookie('push_cookie', True, max_age=max_age, expires=expires)
        except:
            from stacktrace.models import Error
            try:
                Error.objects.create(user=request.user if request.user.is_authenticated else None, stack_trace=get_current_exception(), notes='Logged by users middleware.')
            except: pass
            import traceback
            from feed.middleware import set_current_exception, get_current_exception
            set_current_exception(traceback.format_exc())
            print(traceback.format_exc())
        response = get_response(request)
        return response
    return middleware
