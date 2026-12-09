"""Answer the fixed monthly rental questions using asynchronous MCP reads."""

from viya_cron.viya_job.question_prompts import QUESTION_PROMPTS
from viya_cron.windows_llm.agent import Agent, AgentContext
from viya_cron.windows_llm.answer_pipeline import (
    AnswerReason,
    AnswerResult,
    AnswerStatus,
    AnswerTableSource,
    ArenaMonthRows,
    QuestionId,
    TableAnswerSource,
    TableQuestionHandler,
)
from viya_cron.windows_llm.async_mcp_table_probe import AsyncMCPTableProbe, MCPTableQueryError
from viya_cron.windows_llm.question_processor import QuestionAnswer
from viya_cron.windows_llm.questions.q6.handler import Q6Handler
from viya_cron.windows_llm.table_probe import ARENA_MONTH_TABLES, RentalRow, parse_arena_month_rows


class ArenaMonthAnswerService:
    def __init__(self, table_probe: AsyncMCPTableProbe, agent: Agent) -> None:
        self._table_probe = table_probe
        self._agent = agent

    async def answer(self, handler: type[TableQuestionHandler]) -> QuestionAnswer:
        question_id = handler.question_id.value
        data = await self._read_months(question_id, handler.months)
        if isinstance(data, AnswerResult):
            return await self._conclude(data)
        source = data.sources[0] if len(data.sources) == 1 else None
        return await self._conclude(data.with_provenance(handler.evaluate(data.rows, source)))

    async def answer_coverage(self) -> QuestionAnswer:
        question_id = QuestionId.Q6.value
        months: list[str] = []
        sources: list[TableAnswerSource] = []
        try:
            for month, table_name in ARENA_MONTH_TABLES.items():
                lookup = await self._table_probe.table_exists(table_name=table_name)
                if lookup.exists:
                    months.append(month)
                    sources.append(TableAnswerSource(lookup.table_name))
        except MCPTableQueryError:
            return await self._conclude(AnswerResult(
                question_id, AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED,
            ))

        if Q6Handler.months[0] not in months:
            return await self._conclude(Q6Handler.evaluate_coverage(tuple(months), tuple(sources)))

        data = await self._read_months(question_id, Q6Handler.months)
        if isinstance(data, AnswerResult):
            return await self._conclude(data)
        return await self._conclude(Q6Handler.evaluate_coverage(tuple(months), tuple(sources), data))

    async def _read_months(self, question_id: str, months: tuple[str, ...]) -> ArenaMonthRows | AnswerResult:
        tables: list[tuple[AnswerTableSource, tuple[RentalRow, ...]]] = []
        for month in months:
            table_name = ARENA_MONTH_TABLES[month]
            try:
                existence = await self._table_probe.table_exists(table_name=table_name)
                if not existence.exists:
                    return AnswerResult(
                        question_id, AnswerStatus.INDETERMINATE, reason=AnswerReason.SOURCE_MISSING,
                    )
                lookup = await self._table_probe.read_table(table_name=table_name)
            except MCPTableQueryError:
                return AnswerResult(
                    question_id, AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED,
                )

            source = TableAnswerSource(lookup.table_name)
            try:
                rows = parse_arena_month_rows(lookup.rows, month)
            except ValueError:
                return AnswerResult(
                    question_id, AnswerStatus.INDETERMINATE, source=source,
                    reason=AnswerReason.INVALID_SOURCE_DATA,
                )
            tables.append((source, rows))
        return ArenaMonthRows.from_tables(tables)

    async def _conclude(self, result: AnswerResult) -> QuestionAnswer:
        prompt = next(item for item in QUESTION_PROMPTS if item.question_id == result.question_id)
        conclusion = await self._agent.generate(result, AgentContext(prompt.text))
        return QuestionAnswer(result=result, conclusion=conclusion)
