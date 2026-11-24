import json
from agent.answerability import check_answerability
from schemas import AnswerabilityResult

question = ("Do melanoma patients who respond to anti-PD-1 therapy differ from "
            "non-responders in gene expression before treatment?")
result = check_answerability(question, ["GSE91061"])

AnswerabilityResult.model_validate(result)
print("OK - result matches the schema")