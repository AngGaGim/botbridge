import os

from botbridge import BotManager, Message
from botbridge.adapters import ILinkAdapter, WeComAdapter

manager = BotManager()
manager.register("personal", ILinkAdapter())
manager.register("company", WeComAdapter(os.environ["WECOM_BOT_ID"], os.environ["WECOM_SECRET"]))


@manager.on_text()
async def handle(message: Message):
    await message.reply(f"{message.platform} · {message.text}")


if __name__ == "__main__":
    manager.run()
