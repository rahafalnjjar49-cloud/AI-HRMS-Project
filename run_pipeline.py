import json
import os
import django
from core.utils import parse_json_output

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from core.flows.hr_pipeline.flow import HrPipelineFlow
from core.crews import AnswerEvaluationCrew

SAMPLE_RESUME = """
Jane Doe
Backend Engineer

Experience:
- 4 years building REST APIs with Python and Django.
- Designed PostgreSQL schemas and optimised queries.
- Worked with Docker and CI/CD pipelines.

Skills: Python, Django, PostgreSQL, Docker, Git, REST APIs.
Soft skills: clear communicator, mentors junior developers.
"""

def main():
    flow = HrPipelineFlow()
    result = flow.kickoff(
        candidate_resume= SAMPLE_RESUME,
        job_title="Senior Backend Engineer",
        job_description=(
            "We need a backend engineer to build and scale Django REST APIs "
            "backed by PostgreSQL, with strong testing and cloud deployment skills."
        ),
        required_skills="Python, Django, PostgreSQL, AWS, Testing",
    )

    print("\n" + "=" * 60)
    print("SCREENING REPORT")
    print("=" * 60)
    print(result.get("screening_report"))

    print("\n" + "=" * 60)
    print("INTERVIEW QUESTIONS")
    print("=" * 60)
    print(result.get("interview_questions"))
    print("=" * 60)
    if not result.get("interview_questions"):
        print("There is no interview because the candidate's resume was rejected.")
        return
    questions = result.get("interview_questions")
    all_questions = []
    for category, key in (
            ("technical", "technical_questions"),
            ("behavioral", "behavioral_questions"),
            ("follow_up", "follow_up_questions"),
    ):
        for text in questions.get(key, []):
            all_questions.append((category, text))

    all_questions = all_questions[:3]
    qa_blocks = []
    for number, (category, text) in enumerate(all_questions, start=1):
        print(f"\nQuestion {number} of {len(all_questions)} ({category}):\n{text}")
        answer = input("Answer: ")
        qa_blocks.append(f"Q{number} ({category}): {text}\nA{number}: {answer}")
    qa_pairs = "\n\n".join(qa_blocks)

    evaluation_result = AnswerEvaluationCrew().crew().kickoff(
        inputs={
            "job_title": "Senior Backend Engineer",
            "job_description": (
                "We need a backend engineer to build and scale Django REST APIs "
                "backed by PostgreSQL, with strong testing and cloud deployment skills."
            ),
            "required_skills": "Python, Django, PostgreSQL, AWS, Testing",
            "screening_report": json.dumps(result.get("screening_report")),
            "qa_pairs": qa_pairs,
        }
    )
    evaluation = parse_json_output(evaluation_result.raw)

    screening_score = float(result["screening_report"].get("score", 0))
    interview_score = float(evaluation.get("interview_score", 0))
    final_score = round(0.4 * screening_score + 0.6 * interview_score, 1)

    print("\n" + "=" * 60)
    print("INTERVIEW EVALUATION")
    print("=" * 60)
    print(json.dumps(evaluation, indent=2, ensure_ascii=False))
    print(f"\nScreening: {screening_score} | Interview: {interview_score} | FINAL: {final_score}")

if __name__ == "__main__":
    main()