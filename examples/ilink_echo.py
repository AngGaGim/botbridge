from botbridge import Bot, Message
from botbridge.adapters import ILinkAdapter

bot = Bot(ILinkAdapter(name="personal"))


@bot.on_text()
async def echo(message: Message):
    await message.reply(message.text)


if __name__ == "__main__":
    bot.run()
