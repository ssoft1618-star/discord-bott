import discord
import asyncio
import os
from discord.sinks import WaveSink
from datetime import datetime

TOKEN = os.environ["TOKEN"]

intents = discord.Intents.none()
intents.guilds = True
intents.voice_states = True

bot = discord.Bot(intents=intents)
sessions = {}


@bot.event
async def on_ready():
    print(f"Бот запущен: {bot.user}")


def make_filename(guild_id: int) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"record_{guild_id}_{ts}"


async def after_recording(sink: WaveSink, guild_id: int, channel_id: int):
    """Вызывается после stop_recording. Сохраняет и отправляет записи."""
    channel = bot.get_channel(channel_id)
    if channel is None:
        print("Канал не найден, записи потеряны")
        return

    files = []
    for user_id, audio in sink.audio_data.items():
        fname = f"{make_filename(guild_id)}_user{user_id}.wav"
        with open(fname, "wb") as f:
            f.write(audio.file.read())
        files.append(discord.File(fname))

    if files:
        # Discord разрешает максимум 10 вложений на сообщение
        for i in range(0, len(files), 10):
            part = files[i:i + 10]
            await channel.send(
                f"🎙 Запись завершена. Файлов: {len(part)}",
                files=part
            )
    else:
        await channel.send("⚠️ Аудиоданных нет — возможно, никто не говорил во время записи.")

    # Чистим файлы с диска
    for f in files:
        try:
            os.remove(f.name)
        except OSError:
            pass


@bot.slash_command(name="record", description="Начать голосовой обзвон с записью")
async def record(ctx):
    if not ctx.author.voice or not ctx.author.voice.channel:
        await ctx.respond("Ты должен находиться в голосовом канале.", ephemeral=True)
        return

    guild_id = ctx.guild.id
    if guild_id in sessions:
        await ctx.respond("Запись уже запущена.", ephemeral=True)
        return

    channel = ctx.author.voice.channel
    await ctx.defer()

    # --- ИСПРАВЛЕНИЕ: Работа с существующим подключением ---
    existing_vc = ctx.guild.voice_client

    if existing_vc and existing_vc.is_connected():
        if existing_vc.channel == channel:
            vc = existing_vc
        else:
            await existing_vc.move_to(channel)
            vc = existing_vc
    else:
        try:
            vc = await channel.connect(timeout=30, reconnect=True)
        except Exception as e:
            await ctx.respond(f"Не удалось подключиться: {e}")
            return

    # --- ИСПРАВЛЕНИЕ: Убрано is_ready(), оставлено is_connected() ---
    # Ждём реального UDP-подключения до 15 секунд
    for _ in range(30):
        if vc.is_connected():
            break
        await asyncio.sleep(0.5)
    else:
        await vc.disconnect(force=True)
        await ctx.respond("⚠️ Голосовое соединение не установилось.")
        return

    # Уведомление участников
    embed = discord.Embed(
        title="🔴 Идёт запись голосового канала",
        description=f"Начата {ctx.author.mention}. Продолжая общаться, вы соглашаетесь на запись.",
        color=discord.Color.red(),
    )
    await channel.send(embed=embed)

    sink = WaveSink()
    vc.start_recording(
        sink,
        lambda s: asyncio.ensure_future(
            after_recording(s, guild_id, ctx.channel.id)
        ),
    )

    sessions[guild_id] = {
        "owner": ctx.author.id,
        "vc": vc,
        "channel_id": ctx.channel.id,
    }
    await ctx.respond(f"✅ Запись начата. Участников в канале: {len(channel.members)}.")


@bot.slash_command(name="stop", description="Завершить обзвон и сохранить запись")
async def stop(ctx):
    guild_id = ctx.guild.id
    session = sessions.get(guild_id)

    if session is None:
        await ctx.respond("Сессия не запущена.", ephemeral=True)
        return

    if session["owner"] != ctx.author.id and not ctx.author.guild_permissions.administrator:
        await ctx.respond("Остановить может только создатель или администратор.", ephemeral=True)
        return

    vc = session["vc"]
    sessions.pop(guild_id, None)

    if vc.is_recording():
        vc.stop_recording()  # после этого сработает after_recording
    if vc.is_connected():
        await vc.disconnect(force=True)

    await ctx.respond("⏹ Сессия завершена, обрабатываю запись...")


@bot.slash_command(name="pause", description="Поставить запись на паузу")
async def pause(ctx):
    vc = sessions.get(ctx.guild.id, {}).get("vc")
    if not vc or not vc.is_recording():
        await ctx.respond("Нечего ставить на паузу.", ephemeral=True)
        return
    vc.pause_recording()
    await ctx.respond("⏸ Запись на паузе.")


@bot.slash_command(name="resume", description="Продолжить запись")
async def resume(ctx):
    vc = sessions.get(ctx.guild.id, {}).get("vc")
    if not vc or not vc.is_paused():
        await ctx.respond("Запись не на паузе.", ephemeral=True)
        return
    vc.resume_recording()
    await ctx.respond("▶️ Запись продолжена.")


bot.run(TOKEN)
