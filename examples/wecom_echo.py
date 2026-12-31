import os

from botbridge import Bot, Message
from botbridge.adapters import WeComAdapter

bot = Bot(WeComAdapter(os.environ["WECOM_BOT_ID"], os.environ["WECOM_SECRET"]))


@bot.on_text()
async def echo(message: Message):
    async with message.reply_stream() as stream:
        await stream.write("收到：")
        await stream.write(message.text)


if __name__ == "__main__":
    bot.run()
