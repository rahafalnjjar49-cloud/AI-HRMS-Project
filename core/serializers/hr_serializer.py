from rest_framework import serializers

from core.models import AnswerEvaluation, InterviewAnswer, InterviewSession


class InterviewAnswerSerializer(serializers.ModelSerializer):
    class Meta:
        model = InterviewAnswer
        fields = ["order", "category", "question_text", "answer_text", "answered_at"]
        read_only_fields = fields


class AnswerEvaluationSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnswerEvaluation
        fields = "__all__"
        read_only_fields = [f.name for f in AnswerEvaluation._meta.fields]


class InterviewSessionSerializer(serializers.ModelSerializer):
    answers = InterviewAnswerSerializer(many=True, read_only=True)
    evaluation = AnswerEvaluationSerializer(read_only=True)
    total_questions = serializers.IntegerField(read_only=True)

    class Meta:
        model = InterviewSession
        fields = [
            "id", "candidate", "job_position", "question_set", "screening_result",
            "questions", "current_index", "total_questions", "status",
            "candidate_number", "hr_number",
            "created_at", "started_at", "completed_at",
            "answers", "evaluation",
        ]
        read_only_fields = fields


class SendInterviewSerializer(serializers.Serializer):
    candidate_id = serializers.IntegerField()
    job_position_id = serializers.IntegerField()


class RecordAnswerSerializer(serializers.Serializer):
    text = serializers.CharField(allow_blank=True)
