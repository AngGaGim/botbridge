import os

import typer

from . import Bot
from .adapters import ILinkAdapter, WeComAdapter

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000):
    """Start a single-owner REST gateway."""
    try:
        import uvicorn

        from .server import create_app
    except ImportError:
        raise typer.BadParameter("Install the server extra") from None
    uvicorn.run(create_app(), host=host, port=port, access_log=False)


@app.command()
def echo(platform: str = "ilink", name: str = ""):
    """Echo incoming text. WeCom reads WECOM_BOT_ID and WECOM_SECRET."""
    if platform == "ilink":
        adapter = ILinkAdapter()
    elif platform == "wecom":
        adapter = WeComAdapter(os.environ["WECOM_BOT_ID"], os.environ["WECOM_SECRET"])
    else:
        raise typer.BadParameter("Choose ilink or wecom")
    bot = Bot(adapter, name)

    @bot.on_text()
    async def respond(message):
        await message.reply(message.text)

    @bot.on_connected()
    async def connected(bot):
        typer.echo(f"{bot.name} connected")

    @bot.on_error()
    async def error(exc):
        typer.echo(type(exc).__name__, err=True)

    bot.run()
