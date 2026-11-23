from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from .stream import sse_events
from .views import (
    AgentLoopExecutionViewSet,
    AnomalyEventViewSet,
    BaladiyaTokenObtainPairView,
    MilestoneReportViewSet,
    MunicipalityViewSet,
    OnChainZKReceiptViewSet,
    ProposalViewSet,
    RegisterView,
    TrancheViewSet,
    VoteViewSet,
    agent_approve,
    agent_reject,
    darja_intent_webhook,
)

router = DefaultRouter()
router.register(r"municipalities", MunicipalityViewSet, basename="municipality")
router.register(r"proposals", ProposalViewSet, basename="proposal")
router.register(r"votes", VoteViewSet, basename="vote")
router.register(r"milestones", MilestoneReportViewSet, basename="milestone")
router.register(r"tranches", TrancheViewSet, basename="tranche")
router.register(r"anomalies", AnomalyEventViewSet, basename="anomaly")
router.register(r"agent-executions", AgentLoopExecutionViewSet, basename="agent-execution")
router.register(r"zk-receipts", OnChainZKReceiptViewSet, basename="zk-receipt")

urlpatterns = [
    path("api/auth/register/", RegisterView.as_view(), name="register"),
    path("api/auth/token/", BaladiyaTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/auth/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/v1/darja-intent/", darja_intent_webhook, name="darja_intent"),
    path("api/v1/agent/<str:thread_id>/approve/", agent_approve, name="agent_approve"),
    path("api/v1/agent/<str:thread_id>/reject/", agent_reject, name="agent_reject"),
    path("api/v1/stream/", sse_events, name="sse_events"),
    path("api/v1/", include(router.urls)),
]
