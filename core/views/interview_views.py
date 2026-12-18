import logging

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import Candidate, InterviewSession, JobPosition
from core.serializers import (
    AnswerEvaluationSerializer,
    InterviewSessionSerializer,
    RecordAnswerSerializer,
    SendInterviewSerializer,
)
from core.services import InterviewSessionService
from core.services.whatsapp import WhatsAppService

logger = logging.getLogger(__name__)


def _error(message, code):
    return Response({"detail": message}, status=code)


@api_view(["POST"])
def send_interview(request):
    serializer = SendInterviewSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    try:
        candidate = Candidate.objects.get(pk=serializer.validated_data["candidate_id"])
        job = JobPosition.objects.get(pk=serializer.validated_data["job_position_id"])
    except (Candidate.DoesNotExist, JobPosition.DoesNotExist):
        return _error("Candidate or job position not found.", status.HTTP_404_NOT_FOUND)

    try:
        session, invite = InterviewSessionService.send_invite(candidate, job)
    except ValueError as exc:
        return _error(str(exc), status.HTTP_400_BAD_REQUEST)
    except Exception:  # noqa: BLE001
        logger.exception("send_invite failed")
        return _error("Unexpected error.", status.HTTP_500_INTERNAL_SERVER_ERROR)

    body = {"session": InterviewSessionSerializer(session).data, "invite_text": invite}

    if WhatsAppService.can_send():
        try:
            WhatsAppService.send("whatsapp:" + session.candidate_number, invite)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Twilio send failed")
            body["warning"] = f"Invite not delivered: {exc}"
    return Response(body, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def interview_session_detail(request, pk):
    try:
        session = InterviewSession.objects.get(pk=pk)
    except InterviewSession.DoesNotExist:
        return _error("Interview session not found.", status.HTTP_404_NOT_FOUND)
    return Response(InterviewSessionSerializer(session).data)


@api_view(["POST"])
def record_answer(request, pk):
    serializer = RecordAnswerSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    try:
        session = InterviewSession.objects.get(pk=pk)
    except InterviewSession.DoesNotExist:
        return _error("Interview session not found.", status.HTTP_404_NOT_FOUND)

    try:
        result = InterviewSessionService.record_reply(session, serializer.validated_data["text"])
    except ValueError as exc:
        return _error(str(exc), status.HTTP_400_BAD_REQUEST)
    except Exception:  # noqa: BLE001
        logger.exception("record_reply failed")
        return _error("Unexpected error.", status.HTTP_500_INTERNAL_SERVER_ERROR)

    session.refresh_from_db()
    return Response({**result, "status": session.status})


@api_view(["POST"])
def evaluate_interview(request, pk):
    try:
        session = InterviewSession.objects.get(pk=pk)
    except InterviewSession.DoesNotExist:
        return _error("Interview session not found.", status.HTTP_404_NOT_FOUND)

    try:
        evaluation = InterviewSessionService.evaluate(session)
    except ValueError as exc:
        return _error(str(exc), status.HTTP_400_BAD_REQUEST)
    except Exception:  # noqa: BLE001
        logger.exception("evaluate failed")
        return _error("Unexpected error.", status.HTTP_500_INTERNAL_SERVER_ERROR)
    return Response(AnswerEvaluationSerializer(evaluation).data, status=status.HTTP_201_CREATED)
