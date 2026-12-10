#Actionableitems , decision , questions 

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough, RunnableLambda

from core.llm import get_llm as _get_llm


def get_llm():
    return _get_llm(temperature=0.2)



def build_chain(system_prompt : str):
    llm = get_llm()
    return (
        RunnablePassthrough() | RunnableLambda(lambda x : {"text" : x}) |ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        ("human","{text}"),
    ]) | llm |StrOutputParser()
    )

def extract_action_items(transcript: str) -> str:
    chain = build_chain(
        "You are an expert analyst of meetings, interviews, lectures and podcasts. "
        "From the transcript, extract everything a listener could act on: concrete "
        "tasks, next steps, advice given to the audience, practice suggestions, and "
        "resources worth checking out (tools, websites, books). For each provide:\n"
        "- Task or recommendation\n"
        "- Owner / Audience (who is responsible, or 'Listeners/Viewers' if general advice)\n"
        "- Deadline (if mentioned, else write 'Not specified')\n\n"
        "Prefer extracting something useful over returning nothing — tips, habits and "
        "recommended resources all count. Format as a numbered list. Only if the "
        "transcript contains no advice, task, recommendation or resource at all, reply "
        "exactly 'No action items found.'"
    )

    return chain.invoke(transcript)


def extract_key_decisions(transcript: str) -> str:
    chain = build_chain(
        "You are an expert analyst of meetings, interviews, lectures and podcasts. "
        "From the transcript, extract the key decisions made, the main conclusions "
        "reached, and the core takeaways or viewpoints the speakers express. Treat "
        "stated opinions, preferences and conclusions about the topic as takeaways. "
        "Format as a numbered list. Only if the transcript reaches no conclusion and "
        "states no viewpoint at all, reply exactly 'No key decisions found.'"
    )
    return chain.invoke(transcript)


def extract_questions(transcript: str) -> str:
    chain = build_chain(
        "You are an expert analyst of meetings, interviews, lectures and podcasts. "
        "From the transcript, extract unresolved questions, open topics needing "
        "follow-up, discussion questions posed to the speakers or audience, and "
        "questions the transcript raises but leaves unanswered. "
        "Format as a numbered list. Only if there is genuinely nothing open, reply "
        "exactly 'No open questions found.'"
    )
    return chain.invoke(transcript)