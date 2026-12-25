"""Intelligent Agent Skill Registry (inspired by modular multi-skill agents)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AgentSkill:
    """Defines a reusable capability whose trigger is decided dynamically by the LLM."""

    name: str
    description: str
    trigger_guidance: str
    execution_strategy: str


SKILL_REGISTRY: tuple[AgentSkill, ...] = (
    AgentSkill(
        name="compare_products",
        description="Compare prices, delivery times, or ratings for a product/food item across 2+ installed apps.",
        trigger_guidance=(
            "Trigger ONLY when the user explicitly asks to compare, find the cheapest option, or check best price "
            "across apps. If the user already named a specific app or did not ask to compare, do NOT trigger this."
        ),
        execution_strategy=(
            "Create 1 low-risk search subtask per relevant installed app (e.g., Swiggy + Zomato, or Amazon + Flipkart; "
            "fallback to Chrome search if only 1 app is installed) to read the item's price/ETA/rating. "
            "Do NOT place any order yet; summarize the comparison and ask which one to order."
        ),
    ),
    AgentSkill(
        name="multi_app_chain",
        description="Extract live info from one app (e.g. Maps ETA, battery, or UPI history) and pass it into another app.",
        trigger_guidance="Trigger when the request depends on live data from a first app before acting in a second app.",
        execution_strategy=(
            "Put the data-gathering subtask first (risk_level='low') and the action subtask second, referencing "
            "'{PREVIOUS_RESULT}' in the second subtask's goal so the orchestrator injects the live value."
        ),
    ),
    AgentSkill(
        name="smart_comms",
        description="Read, summarize, or reply to messages/calls on WhatsApp, Telegram, or SMS.",
        trigger_guidance="Trigger for messaging, replying, muting chats, or checking recent messages.",
        execution_strategy=(
            "Reading/muting is risk_level='low'. Sending a message is always risk_level='high' with a short "
            "confirmation_prompt in the user's exact language."
        ),
    ),
    AgentSkill(
        name="ride_and_commute",
        description="Check cab/auto fares or book a ride via Uber, Ola, or Rapido.",
        trigger_guidance="Trigger for booking a cab/auto/bike or checking ride ETA/fare.",
        execution_strategy=(
            "Checking fare/ETA is low risk; confirming/booking a ride is always risk_level='high'."
        ),
    ),
    AgentSkill(
        name="device_and_media",
        description="Control phone settings (Wi-Fi, Bluetooth, Power saving, Brightness, Alarms) or play music/video.",
        trigger_guidance="Trigger for device controls, timers/alarms, battery checks, or playing songs/videos.",
        execution_strategy=(
            "Use clear English UI navigation steps (10-15 max_steps for Samsung/Android Settings). "
            "Only use deep_link if you are 100% sure the standard Android URI works."
        ),
    ),
)


def skills_prompt_block() -> str:
    """Render all available skills for the IntentCompiler system prompt."""
    lines = ["Available Agent Skills (pick the best skill_name dynamically based on user intent):"]
    for skill in SKILL_REGISTRY:
        lines.append(
            f"- {skill.name}: {skill.description}\n"
            f"  When to trigger: {skill.trigger_guidance}\n"
            f"  How to plan: {skill.execution_strategy}"
        )
    return "\n".join(lines)
