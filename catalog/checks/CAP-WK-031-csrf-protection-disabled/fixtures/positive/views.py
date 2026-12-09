from django.views.decorators.csrf import csrf_exempt


@csrf_exempt
def update_profile(request):
    return None
