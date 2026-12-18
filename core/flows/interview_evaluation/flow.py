import json
import logging

from crewai.flow import Flow, start

from core.crews import AnswerEvaluationCrew
from core.models import AnswerEvaluation, InterviewSession
from core.utils import parse_json_output
from .schema import InterviewEvaluationState

logger = logging.getLogger(__name__)

VALID_RECOMMENDATIONS = {"proceed", "hold", "reject"}

SCREENING_WEIGHT = 0.4
INTERVIEW_WEIGHT = 0.6


class InterviewEvaluationFlow(Flow[InterviewEvaluationState]):

    @start()
    async def evaluate_answers(self):
        try:
            result = await AnswerEvaluationCrew().crew().kickoff_async(
                inputs={
                    "job_title": self.state.job_title,
                    "job_description": self.state.job_description,
                    "required_skills": self.state.required_skills,
                    "screening_report": self.state.screening_report,
                    "qa_pairs": self.state.qa_pairs,
                }
            )
            self.state.evaluation_output = parse_json_output(result.raw)
        except json.JSONDecodeError as exc:
            logger.error("Evaluator returned invalid JSON: %s", exc)
            self.state.evaluation_output = {"error": "Invalid JSON returned by evaluator agent"}
        return self.state.evaluation_output

    @staticmethod
    def _build_qa_pairs(session) -> str:
        blocks = []
        for answer in session.answers.all():          # ordered by "order"
            blocks.append(
                f"Q{answer.order} ({answer.category}): {answer.question_text}\n"
                f"A{answer.order}: {answer.answer_text}"
            )
        return "\n\n".join(blocks)

    def _persist(self, session):
        output = self.state.evaluation_output or {}

        try:
            interview_score = float(output.get("interview_score", 0))
        except (TypeError, ValueError):
            interview_score = 0.0
        interview_score = max(0.0, min(100.0, interview_score))

        if session.screening_result is not None:
            final_score = (
                SCREENING_WEIGHT * session.screening_result.score
                + INTERVIEW_WEIGHT * interview_score
            )
        else:
            final_score = interview_score
        final_score = round(max(0.0, min(100.0, final_score)), 1)

        recommendation = str(output.get("recommendation", "hold")).lower().strip()
        if recommendation not in VALID_RECOMMENDATIONS:
            recommendation = "hold"

        evaluation, _ = AnswerEvaluation.objects.update_or_create(
            session=session,
            defaults=dict(
                per_answer=output.get("answers", []),
                interview_score=interview_score,
                final_score=final_score,
                strengths=output.get("strengths", []),
                concerns=output.get("concerns", []),
                final_recommendation=recommendation,
                summary=output.get("summary", ""),
                raw_report=output,
            ),
        )
        session.status = InterviewSession.Status.EVALUATED
        session.save(update_fields=["status"])
        return evaluation

    def kickoff(self, session_id):
        session = InterviewSession.objects.select_related(
            "job_position", "screening_result"
        ).get(pk=session_id)

        job = session.job_position
        self.state.session_id = session.id
        self.state.job_title = job.title
        self.state.job_description = job.description
        self.state.required_skills = ", ".join(job.required_skills or [])
        self.state.screening_report = json.dumps(
            session.screening_result.raw_report if session.screening_result else {}
        )
        self.state.qa_pairs = self._build_qa_pairs(session)

        super().kickoff()

        return self._persist(session)
