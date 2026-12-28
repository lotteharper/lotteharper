from django.contrib.auth.decorators import login_required
from django.contrib.auth.decorators import user_passes_test
from vendors.tests import is_vendor
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache, cache_page
from users.tests import is_superuser_or_vendor
from django.views.decorators.cache import patch_cache_control
from django.views.decorators.vary import vary_on_cookie

@cache_page(60*60*24*30)
def cryptapi_verification(request):
    from django.conf import settings
    from django.http import HttpResponse
    return HttpResponse(settings.CRYPTAPI_VERIFICATION, content_type="text/plain")

@cache_page(60*60*24*30)
def llmstxt(request):
    from django.shortcuts import render
    from django.conf import settings
    return render(request, 'misc/llms.txt', {'app_name': settings.SITE_NAME})

#@never_cache
@cache_page(60*60*24*3)
@vary_on_cookie
def blog(request):
    from feed.models import Post
    from feed.feeds import get_post_feeds
    feeds = get_post_feeds()
    from django.shortcuts import render
    from django.conf import settings
    context = {
        'feeds': feeds,
        'posts': Post.objects.filter(feed='private', public=True, private=False, safe=True, posted=True, published=True, recipient=None).exclude(image=None).order_by('-date_posted')[:5],
        'private_posts': Post.objects.filter(feed='private', public=True, private=False, safe=True, posted=True, published=True, recipient=None).exclude(image=None).order_by('-date_posted')[5:15],
        'blog_posts': Post.objects.filter(feed='blog', public=True, private=False, safe=True).order_by('-date_posted')[:10],
        'github_url': settings.GITHUB_URL, 'resume_url': settings.RESUME_URL, 'linkedin_url': settings.LINKEDIN_URL, 'twitter_url': settings.TWITTER_LINK,
        'lightmode': True,
    }
    resp = render(request, 'misc/blog.html', context)
    if request.user.is_authenticated:
        patch_cache_control(resp, private=True)
    else:
        patch_cache_control(resp, public=True)
    return resp

def test(request):
    from django.shortcuts import render
    return render(request, 'misc/test.html')

@never_cache
def logo(request):
    from django.shortcuts import render
    return render(request, 'misc/logo.html')

@login_required
@user_passes_test(is_superuser_or_vendor)
def publickeys(request):
    from django.http import HttpResponse
    import subprocess
    return HttpResponse(subprocess.check_output("catkeys", shell=True))

@cache_page(60*60*24*28)
def opendkimkey(request):
    from django.http import HttpResponse
    import subprocess
    return HttpResponse(subprocess.check_output("opendkimkey", shell=True))

@cache_page(60*60*24*30)
def webmanifest(request):
    from django.shortcuts import render
    return render(request, 'misc/site.webmanifest', {})

@cache_page(60*60*24*28)
def map(request):
    from django.shortcuts import render
    from security.models import UserIpAddress, Session
    latlngs = []
    from django.conf import settings
    for ip in UserIpAddress.objects.all():
        if ip.latitude and ip.longitude: latlngs = latlngs + [(ip.latitude, ip.longitude)]
    import numpy as np
    from sklearn.cluster import DBSCAN
    coords = np.array(latlngs)
    # Haversine metric requires radians:
    kms_per_radian = 6371.0088
    epsilon = 100 / kms_per_radian # 100km radius
    db = DBSCAN(eps=epsilon, min_samples=2, algorithm='ball_tree', metric='haversine').fit(np.radians(coords))
    labels = db.labels_
    groups = {}
    for label, point in zip(labels, latlngs):
        groups.setdefault(label, []).append(point)
    pts = []
    for x in range(len(groups)-1):
        pts = pts + [groups[x][0]]
#    print(pts)
    return render(request, 'misc/map.html', {'title': 'Visitor Map', 'latlngs': pts, 'maps_api_key': settings.GOOGLE_API_KEY})

@cache_page(60*60*24*30)
def adstxt(request):
    from django.shortcuts import render
    return render(request, 'ads.txt')

from django.urls import URLPattern, URLResolver, get_resolver


def list_urls(patterns=None, prefix=""):
    if patterns is None:
        patterns = get_resolver().url_patterns

    urls = []
    for entry in patterns:
        if isinstance(entry, URLPattern):
            urls.append(prefix + str(entry.pattern))
        elif isinstance(entry, URLResolver):
            urls.extend(
                list_urls(entry.url_patterns, prefix + str(entry.pattern))
            )
    return urls


#@never_cache
@cache_page(60*60*24*30)
def service_worker(request):
    from django.http import HttpResponse
    from django.conf import settings
    import os
    all_urls = list_urls()
    sw_path = os.path.join(settings.BASE_DIR, 'templates', 'serviceworker.js')
    try:
        from django.template.loader import render_to_string
        from datetime import datetime
        context = {'timestamp': str(datetime.now().timestamp()).split('.')[0], 'all_urls': all_urls}
        sw_js = render_to_string('serviceworker.js', context)
        return HttpResponse(sw_js, content_type='application/javascript')
    except FileNotFoundError:
        return HttpResponse("Service worker not found", status=404)

@cache_page(60*60*24*30)
def sitemap(request):
    from .sitemap import languages
    from .sitemap import urls
    from .sitemap import vendor_urls
    from .sitemap import surrogate_urls
    from .sitemap import vendor_feeds
    from django.shortcuts import render
    from feed.models import Post
    from django.contrib.auth.models import User
    from django.conf import settings
    from django.utils import timezone
    surrogate_urls = ['/surrogacy/', '/surrogacy/checkout/']
    from translate.languages import SELECTOR_LANGUAGES
    author = User.objects.get(id=settings.MY_ID)
    return render(request, 'misc/sitemap.xml', {'posts': Post.objects.filter(public=True, private=False, published=True).exclude(content=''), 'vendors': User.objects.filter(profile__vendor=True, is_active=True), 'surrogates': User.objects.filter(profile__vendor=True, is_active=True, vendor_profile__activate_surrogacy=True), 'vendor_urls': vendor_urls, 'urls': urls, 'surrogate_urls': surrogate_urls, 'vendor_feeds': vendor_feeds, 'languages': [], 'base_url': settings.BASE_URL, 'date': author.profile.date_joined}, content_type='application/xml')
# SELECTOR_LANGUAGES.keys()

@cache_page(60*60*24)
def news(request):
    from .sitemap import languages
    languages = ['en']
    from django.contrib.auth.models import User
    from django.shortcuts import render
    return render(request, 'misc/news.xml', {'profiles': User.objects.filter(is_active=True, profile__vendor=True), 'surrogates': User.objects.filter(is_active=True, profile__vendor=True, vendor_profile__activate_surrogacy=True), 'posts': Post.objects.filter(public=True, private=False, published=True).exclude(content=''), 'languages': languages, 'base_url': settings.BASE_URL, 'date': timezone.now().strftime('%Y-%m-%d')}, content_type='application/xml')

@cache_page(60*60*24*30*3)
def idscan(request):
    from django.shortcuts import render
    return render(request, 'misc/idscan.html')

@cache_page(60*60*24*30*3)
def ad(request):
    from django.shortcuts import render
    return render(request, 'ad_frame.html', {'hidenavbar': True, 'load_timeout': 0})

@cache_page(60*60*24*30*3)
def verify(request):
    from django.http import HttpResponse
    return HttpResponse('f7fcf64bfb499980d251f6ffb6676460')

def current_time(now):
    from feed.templatetags.app_filters import nts, stime, ampm
    resp = '{} {}'.format(stime(now).capitalize(), ampm(now))
    return resp

def time(request):
    resp = current_time()
    from django.http import HttpResponse
    return HttpResponse(resp)

@csrf_exempt
def authenticated(request):
    from django.http import HttpResponse
    return HttpResponse('y' if request.user.is_authenticated else 'n')

@cache_page(60*60*24*30)
def terms(request):
    from django.shortcuts import render
    from django.conf import settings
    return render(request, 'misc/terms.html', {
        'title': 'Terms and Conditions',
        'city_state': settings.CITY_STATE,
        'address': settings.ADDRESS,
        'phone_number': settings.PHONE_NUMBER,
        'email_address': settings.EMAIL_ADDRESS,
        'agent_name': settings.AGENT_NAME,
    })

def privacy(request):
    from django.shortcuts import render
    return render(request, 'misc/privacy.html', {'title': 'Privacy'})

def get_posts_for_query(request, qs):
    import regex
    from django.utils import timezone
    from feed.models import Post
    from django.conf import settings
    now = timezone.now()
    try:
        now = datetime.datetime.fromtimestamp(int(request.GET.get('time')) / 1000)
    except: pass
    from autocorrect import Speller
    from translate.translate import translate
    from misc.regex import SEARCH_REGEX
    from misc.regex import ESCAPED_QUERIES
#    spell = Speller()
#    qs = spell(qs)
    qs = translate(request, qs, target=settings.DEFAULT_LANG)
    qsplit = qs.split(' ')
    posts = Post.objects.filter(content__icontains=qs.lower(), private=False, published=True, date_posted__lte=now)
    for q in qsplit:
        posts = posts.union(Post.objects.filter(content__icontains=q.lower(), private=False, published=True, date_posted__lte=now))
    posts = posts.order_by('-date_posted')
    pos = []
    for post in posts:
        count = 0
        matches = regex.findall(SEARCH_REGEX.format(qs.lower()), post.content.lower(), flags=regex.IGNORECASE)
        count = count + len(matches) * len(qsplit)
        for q in qsplit:
            matches = regex.findall(SEARCH_REGEX.format(q.lower()), post.content.lower(), flags=regex.IGNORECASE) # | regex.BESTMATCH)
            for match in matches:
                if not match in ESCAPED_QUERIES:
                    count = count + 1
        if count > 0:
            pos = pos + [(post.id, count)]
    pos = sorted(pos, key = lambda x: x[1], reverse=True)
    posts = []
    for post, count in pos:
        post = Post.objects.get(id=post)
        posts = posts + ([post] if (not post.private) or request.user.is_authenticated and post.author in request.user.profile.subscriptions.all() or request.user.is_authenticated and request.user.profile.vendor else [])
    return posts



def get_posts_for_multilingual_query(request, qs):
    from django.utils import timezone
    from feed.models import Post
    from django.conf import settings
    now = timezone.now()
    try:
        now = datetime.datetime.fromtimestamp(int(request.GET.get('time')) / 1000)
    except: pass
    from autocorrect import Speller
    from translate.translate import translate
    import regex
    from misc.regex import SEARCH_REGEX
    from misc.regex import ESCAPED_QUERIES
    from misc.sitemap import languages
    posts = []
    count = 0
    results = [None] * (len(languages) + 1)
    last_threads = []
    threads = [None] * (len(languages) + 1)
    thread_count = 0
    def get_posts_for_query_lang(qs, lang, results, res_count, src):
        pos = []
        from translate.translate import translate
        from feed.models import Post
        import regex
        from misc.regex import SEARCH_REGEX
        from misc.regex import ESCAPED_QUERIES
        from django.conf import settings
        if src != lang:
            qs = translate(None, qs, target=lang, src=settings.DEFAULT_LANG if not src else src)
        qsplit = qs.split(' ')
        from django.utils import timezone
        now = timezone.now()
        try:
            now = datetime.datetime.fromtimestamp(int(request.GET.get('time')) / 1000)
        except: pass
        psts = Post.objects.filter(content__icontains=qs.lower(), private=False, published=True, date_posted__lte=now)
        for q in qsplit:
            psts = psts.union(Post.objects.filter(content__icontains=q.lower(), private=False, published=True, date_posted__lte=now))
        psts = psts.order_by('-date_posted')
        for post in psts:
            count = 0
            matches = regex.findall(SEARCH_REGEX.format(qs.lower()), post.content.lower(), flags=regex.IGNORECASE | regex.BESTMATCH)
            count = count + len(matches) * len(qsplit)
            for q in qsplit:
                matches = regex.findall(SEARCH_REGEX.format(q.lower()), post.content.lower(), flags=regex.IGNORECASE | regex.BESTMATCH)
                for match in matches:
                    if not match in ESCAPED_QUERIES:
                        count = count + 1
            if count > 0:
                pos = pos + [(post.id, count)]
        results[res_count] = pos
    oqs = qs
    qs = translate(request, qs, target=settings.DEFAULT_LANG)
    print('QS is ' + qs)
    print('OQS is ' + oqs)
    import threading
    src = request.LANGUAGE_CODE if request and not request.GET.get('lang', None) else request.GET.get('lang', None) if request.GET.get('lang', None) else settings.DEFAULT_LANG
    threads[thread_count] = threading.Thread(target=get_posts_for_query_lang, args=(qs, settings.DEFAULT_LANG, results, thread_count, settings.DEFAULT_LANG))
    threads[thread_count].start()
    thread_count = thread_count + 1
    for lang in languages:
        threads[thread_count] = threading.Thread(target=get_posts_for_query_lang, args=(oqs, lang, results, thread_count, src))
        threads[thread_count].start()
        thread_count = thread_count + 1
    for i in range(len(threads)):
        if threads[i]: threads[i].join()
    for pos in results:
        if pos:
            pos = sorted(pos, key = lambda x: x[1], reverse=True)
            for post, count in pos:
                post = Post.objects.filter(id=post).first()
                ex = False
                for p in posts:
                    if p.id == post.id:
                        ex = True
                if (not ex) and (post and (not post.private) or request.user.is_authenticated and post.author in request.user.profile.subscriptions.all() or (request.user.is_authenticated and request.user.profile.vendor)):
                    posts = posts + [post]
    return posts

#@login_required
#@user_passes_test(identity_verified, login_url='/verify/', redirect_field_name='next')
@cache_page(60*60*24*30)
def search(request):
    from django.conf import settings
    from django.contrib import messages
    from django.core.paginator import Paginator
    page = 1
    if(request.GET.get('page', None) != None):
        page = int(request.GET.get('page'))
    qs = request.GET.get('q',None)
    posts = []
    if not qs:
        messages.warning(request, "Please enter a valid querystring to search {}".format(settings.SITE_NAME))
        qs = ''
    else:
        posts = get_posts_for_multilingual_query(request, qs) if settings.MULTILINGUAL_SEARCH else get_posts_for_query(request, qs)
    p = Paginator(posts, 10)
    if page > p.num_pages or page < 1:
        messages.warning(request, "The page you requested, " + str(page) + ", does not exist. You have been redirected to the first page.")
        page = 1
    template_name = 'misc/search.html'
    if request.GET.get('grid'):
        template_name = 'feed/profile_grid.html'
    from django.shortcuts import render
    return render(request, template_name, {
        'title': 'Search {}'.format(settings.SITE_NAME),
        'posts': p.page(page),
        'count': p.count,
        'page_obj': p.get_page(page),
        'query': request.GET.get('q', None),
        'full': request.GET.get('grid'),
    })

@cache_page(60*60*24*30*3)
def robotstxt(request):
    from django.shortcuts import render
    return render(request, 'robots.txt')

@csrf_exempt
def upload_video_api(request):
    return False
    from django.http import HttpResponse
    from .forms import UploadForm
    from django.conf import settings
    if not request.GET.get('k', None) == settings.UPLOAD_KEY: return HttpResponse(400)
    if request.method == 'POST':
        form = UploadForm(request.POST, request.FILES)
        if form.is_valid():
            from django.contrib.auth.models import User
            user = User.objects.get(id=settings.MY_ID)
            form.instance.user = user
            recording = form.save()
            from live.models import VideoRecording, VideoCamera
            from live.models import get_file_path
            import pytz, os, traceback
            from django.conf import settings
            from recordings.youtube import upload_youtube
            from better_profanity import profanity
            count = 0
            if recording:
                cameras = VideoCamera.objects.filter(name='private*', user=user).order_by('-last_frame')
                print(recording.camera)
                print(cameras)
                camera = cameras.first()
                from live.duration import get_duration
                if camera.upload and get_duration(recording.file.path) > settings.LIVE_INTERVAL/1000 * 1.5:
                    try:
                        if not (recording.file and os.path.exists(recording.file.path)):
                            print('Getting file from bucket for upload')
                            full_path = os.path.join(settings.BASE_DIR, 'media/', get_file_path(None, 'rec.mp4'))
                            with recording.file_processed.storage.open(str(recording.file_processed.name), mode='rb') as bucket_file:
                                with open(full_path, "wb") as video_file:
                                    video_file.write(bucket_file.read())
                                video_file.close()
                            bucket_file.close()
                            recording.file = full_path
                            recording.save()
                    except:
                        return HttpResponse(traceback.format_exc())
                    try:
                        upload_youtube(user, recording.file.path, profanity.censor(camera.title[:67-len(recording.last_frame.astimezone(pytz.timezone(settings.TIME_ZONE)).strftime('%A %B %d, %Y %H:%M:%S'))]) + ' - ' + recording.last_frame.astimezone(pytz.timezone(settings.TIME_ZONE)).strftime('%A %B %d, %Y %H:%M:%S'), profanity.censor(camera.description) + ' - ' + profanity.censor(recording.transcript[:4000 - 3]), [tag for tag in camera.tags.split(',')], category='22', privacy_status='public', age_restricted=not recording.public)
                        recording.uploaded = True
                        recording.save()
                        os.remove(recording.file.path)
                        return HttpResponse(status_code=200)
                    except:
                        recording.uploaded = False
                        print(traceback.format_exc())
                    recording.save()
                    return HttpResponse(status_code=500)
    return HttpResponse(status_code=500)
