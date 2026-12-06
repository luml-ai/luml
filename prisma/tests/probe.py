from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message


async def handle(harness: MockHarness, message: Message) -> None:
    receipt = harness.memory / str(message.id)
    receipt.write_text(f"{harness.setup['name']}{message.content['text']}")
