"""Run Q1's named lookup, business decision, and conclusion generation."""

from viya_cron.viya_job.question_prompts import QUESTION_PROMPTS
from viya_cron.windows_llm.agent import Agent, AgentContext
from viya_cron.windows_llm.answer_pipeline import AnswerSource, QuestionId
from viya_cron.windows_llm.async_mcp_table_probe import AsyncMCPTableProbe, MCPTableQueryError
from viya_cron.windows_llm.question_processor import QuestionAnswer
from viya_cron.windows_llm.questions.q1.handler import evaluate_q1, q1_query_failed


_TABLE_NAME = "TAIPEI_ARENA_202601_V2"
_QUESTION = next(prompt for prompt in QUESTION_PROMPTS if prompt.question_id == QuestionId.Q1.value)


class Q1AnswerService:
    def __init__(self, table_probe: AsyncMCPTableProbe, agent: Agent) -> None:
        self._table_probe = table_probe
        self._agent = agent

    async def answer(self) -> QuestionAnswer:
        try:
            lookup = await self._table_probe.read_table(table_name=_TABLE_NAME)
        except MCPTableQueryError:
            result = q1_query_failed()
        else:
            source = AnswerSource(caslib=None, table_name=lookup.table_name)
            result = evaluate_q1(lookup.rows, source=source)
        conclusion = await self._agent.generate(result, AgentContext(_QUESTION.text))
        return QuestionAnswer(result=result, conclusion=conclusion)
