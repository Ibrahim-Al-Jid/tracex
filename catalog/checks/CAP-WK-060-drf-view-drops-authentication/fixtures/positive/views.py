from rest_framework.views import APIView


class WidgetView(APIView):
    authentication_classes = []

    def get(self, request):
        return Response({})
