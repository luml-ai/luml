from typing import TypedDict

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.graph import MessagesState, StateGraph
from langgraph.pregel import Pregel


class QuestionState(TypedDict):
    question: str
    answer: str


class QuestionInput(TypedDict):
    question: str


def answer(state: QuestionState) -> dict[str, str]:
    return {"answer": state["question"].upper()}


def build_graph() -> Pregel:
    builder = StateGraph(QuestionState)
    builder.add_node("respond", answer)
    builder.set_entry_point("respond")
    builder.set_finish_point("respond")
    return builder.compile()


def build_explicit_graph() -> Pregel:
    builder = StateGraph(QuestionState, input_schema=QuestionInput)
    builder.add_node("respond", answer)
    builder.set_entry_point("respond")
    builder.set_finish_point("respond")
    return builder.compile()


def build_chat_graph() -> Pregel:
    model = FakeListChatModel(responses=["pong"])

    def chat(state: MessagesState) -> dict:
        return {"messages": [model.invoke(state["messages"])]}

    builder = StateGraph(MessagesState)
    builder.add_node("chat", chat)
    builder.set_entry_point("chat")
    builder.set_finish_point("chat")
    return builder.compile()


graph = build_graph()
