from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message


async def handle(harness: MockHarness, message: Message) -> None:
    receipt = harness.memory / str(message.id)
    receipt.write_text(f"{harness.setup['name']}{message.content['text']}")


async def read_role(harness: MockHarness, message: Message) -> None:
    role = harness.setup["role"]
    assert isinstance(role, str)
    (harness.memory / str(message.id)).write_text(role, encoding="utf-8")
