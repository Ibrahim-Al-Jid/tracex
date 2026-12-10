from rest_framework.generics import ListCreateAPIView
from rest_framework.views import APIView


class ItemList(ListCreateAPIView):
    authentication_classes = []


class AuditView(LoggedMixin, APIView):
    authentication_classes = []
