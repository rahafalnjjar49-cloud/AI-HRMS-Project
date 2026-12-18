import logging
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import (
    InterviewAnswer,
    InterviewQuestionSet,
    InterviewSession,
    ScreeningResult,
)

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = [InterviewSession.Status.INVITED, InterviewSession.Status.IN_PROGRESS]


class InterviewSessionService:
    """All the interview RULES live here.

    Rule 4: this service NEVER talks to Twilio. It returns the text that
    should be sent, and the WhatsApp layer is the one that sends it.
    """

    # ------------------------------------------------------------------
    @staticmethod
    def normalize_phone(raw: str) -> str:
        """'whatsapp:+962 79-123 4567' -> '+962791234567'."""
        text = (raw or "").strip()
        if text.lower().startswith("whatsapp:"):
            text = text[len("whatsapp:"):]
        digits = re.sub(r"\D", "", text)       # keep digits only
        return f"+{digits}" if digits else ""

    # ------------------------------------------------------------------
    @staticmethod
    def send_invite(candidate, job_position, hr_number: str = ""):
        """Create a session and return (session, invite_text)."""
        screening = (
            ScreeningResult.objects.filter(candidate=candidate, job_position=job_position)
            .order_by("-generated_at")
            .first()
        )
        if screening is None:
            raise ValueError("Run screening first.")
        if screening.recommendation == ScreeningResult.Recommendation.REJECT:
            raise ValueError("This candidate was rejected at screening and cannot be interviewed.")

        question_set = (
            InterviewQuestionSet.objects.filter(candidate=candidate, job_position=job_position)
            .order_by("-generated_at")
            .first()
        )
        if question_set is None:
            raise ValueError("No interview questions found. Run screening first.")

        if not (candidate.phone or "").strip():
            raise ValueError("Candidate has no phone number.")

        number = InterviewSessionService.normalize_phone(candidate.phone)
        if not number:
            raise ValueError("Candidate has no phone number.")

        if InterviewSession.objects.filter(
            candidate=candidate, job_position=job_position, status__in=ACTIVE_STATUSES
        ).exists():
            raise ValueError("An interview is already in progress for this candidate.")

        # Flatten: technical first, then behavioral, then follow-up.
        questions = []
        for category, items in (
            ("technical", question_set.technical_questions),
            ("behavioral", question_set.behavioral_questions),
            ("follow_up", question_set.follow_up_questions),
        ):
            for text in items or []:
                questions.append({"category": category, "text": text})

        # Handy while testing on a trial Twilio account (limited messages).
        limit = getattr(settings, "INTERVIEW_MAX_QUESTIONS", None)
        if limit:
            questions = questions[:limit]

        if not questions:
            raise ValueError("The question set is empty.")

        session = InterviewSession.objects.create(
            candidate=candidate,
            job_position=job_position,
            question_set=question_set,
            screening_result=screening,
            questions=questions,
            status=InterviewSession.Status.INVITED,
            candidate_number=number,
            hr_number=hr_number or "",
        )

        first_name = candidate.full_name.split()[0]
        invite = (
            f"Hi {first_name}, you've been invited to a short written interview "
            f"for {job_position.title} ({session.total_questions} questions). "
            f"Reply START when you're ready."
        )
        return session, invite

    # ------------------------------------------------------------------
    @staticmethod
    def find_active_session(from_number: str):
        """The invited / in_progress session for this phone, or None."""
        number = InterviewSessionService.normalize_phone(from_number)
        if not number:
            return None
        return (
            InterviewSession.objects.filter(
                candidate_number=number, status__in=ACTIVE_STATUSES
            )
            .order_by("-created_at")
            .first()
        )

    # ------------------------------------------------------------------
    @staticmethod
    def record_reply(session, text: str) -> dict:
        """Handle ONE candidate message. Returns {"reply": str, "finished": bool}."""
        body = (text or "").strip()

        # --- state: invited -------------------------------------------------
        if session.status == InterviewSession.Status.INVITED:
            if body.upper() == "START":
                session.status = InterviewSession.Status.IN_PROGRESS
                session.started_at = timezone.now()
                session.save(update_fields=["status", "started_at"])
                return {"reply": InterviewSessionService.format_question(session), "finished": False}
            return {"reply": "Reply START when you're ready.", "finished": False}

        # --- state: in_progress --------------------------------------------
        if session.status != InterviewSession.Status.IN_PROGRESS:
            return {"reply": "This interview is closed.", "finished": False}

        if not body:
            return {"reply": InterviewSessionService.format_question(session), "finished": False}

        question = session.questions[session.current_index]
        # Answer + new current_index are saved together or not at all.
        with transaction.atomic():
            InterviewAnswer.objects.create(
                session=session,
                order=session.current_index + 1,
                category=question["category"],
                question_text=question["text"],
                answer_text=body,
            )
            session.current_index += 1
            finished = session.current_index >= session.total_questions
            if finished:
                session.status = InterviewSession.Status.COMPLETED
                session.completed_at = timezone.now()
                session.save(update_fields=["current_index", "status", "completed_at"])
            else:
                session.save(update_fields=["current_index"])

        if finished:
            return {
                "reply": "Thank you, that's everything. HR will be in touch.",
                "finished": True,
            }
        return {"reply": InterviewSessionService.format_question(session), "finished": False}

    # ------------------------------------------------------------------
    @staticmethod
    def evaluate(session):
        """Run the evaluation flow and return the AnswerEvaluation."""
        if session.status != InterviewSession.Status.COMPLETED:
            raise ValueError("The interview is not completed yet.")

        # Lazy import so CrewAI isn't loaded when Django starts.
        from core.flows.interview_evaluation.flow import InterviewEvaluationFlow

        InterviewEvaluationFlow().kickoff(session_id=session.id)
        session.refresh_from_db()
        return session.evaluation

    # ------------------------------------------------------------------
    @staticmethod
    def format_question(session) -> str:
        q = session.questions[session.current_index]
        category = q["category"].replace("_", "-")
        return (
            f"Question {session.current_index + 1} of {session.total_questions} "
            f"({category}):\n{q['text']}"
        )

    @staticmethod
    def format_evaluation_for_hr(evaluation) -> str:
        session = evaluation.session
        screening = session.screening_result

        def bullets(items):
            return "\n".join(f"  - {i}" for i in items) if items else "  —"

        screening_score = f"{screening.score:g}/100" if screening else "—"
        return (
            f"*Interview result* — {session.candidate.full_name} / {session.job_position.title}\n"
            f"Screening score: {screening_score}\n"
            f"Interview score: {evaluation.interview_score:g}/100\n"
            f"Final score: {evaluation.final_score:g}/100\n"
            f"Recommendation: {evaluation.get_final_recommendation_display()}\n"
            f"Strengths:\n{bullets(evaluation.strengths)}\n"
            f"Concerns:\n{bullets(evaluation.concerns)}\n"
            f"Summary: {evaluation.summary or '—'}"
        )
