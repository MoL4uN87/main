import asyncio
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable, List

from telegram import InputMediaPhoto, InputMediaVideo, Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from yt_dlp import YoutubeDL

THREADS_URL_RE = re.compile(r"https?://(www\.)?threads\.net/[^\s]+", re.IGNORECASE)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("threads-bot")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await update.message.reply_text(
        "Отправьте ссылку на пост Threads, и я скачаю фото или видео."
    )


def is_threads_url(text: str) -> bool:
    return bool(THREADS_URL_RE.search(text))


def _download_threads_media(url: str, output_dir: Path) -> List[Path]:
    ydl_opts = {
        "outtmpl": str(output_dir / "%(title).120s.%(ext)s"),
        "format": "best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    with YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    files = [path for path in output_dir.iterdir() if path.is_file() and not path.name.endswith(".part")]
    return sorted(files, key=lambda p: p.name)


def _split_media(files: Iterable[Path]) -> tuple[list[Path], list[Path]]:
    images: list[Path] = []
    videos: list[Path] = []
    for file in files:
        ext = file.suffix.lower()
        if ext in IMAGE_EXTS:
            images.append(file)
        elif ext in VIDEO_EXTS:
            videos.append(file)
    return images, videos


def _build_media_group(paths: Iterable[Path]) -> list:
    media_group = []
    for path in paths:
        ext = path.suffix.lower()
        if ext in IMAGE_EXTS:
            media_group.append(InputMediaPhoto(media=path.open("rb")))
        elif ext in VIDEO_EXTS:
            media_group.append(InputMediaVideo(media=path.open("rb")))
    return media_group


def _cleanup_media_group(media_group: Iterable) -> None:
    for item in media_group:
        if hasattr(item, "media") and hasattr(item.media, "close"):
            try:
                item.media.close()
            except Exception:
                logger.exception("Не удалось закрыть файл медиа")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    text = update.message.text or ""
    if not is_threads_url(text):
        await update.message.reply_text("Пожалуйста, отправьте ссылку на Threads.")
        return

    await update.message.reply_text("Скачиваю медиа, подождите…")

    with tempfile.TemporaryDirectory(prefix="threads-", dir=None) as temp_dir:
        output_dir = Path(temp_dir)
        try:
            files = await asyncio.to_thread(_download_threads_media, text, output_dir)
        except Exception:
            logger.exception("Ошибка загрузки медиа")
            await update.message.reply_text(
                "Не удалось скачать медиа. Проверьте ссылку или попробуйте позже."
            )
            return

        if not files:
            await update.message.reply_text("Медиа не найдено в этом посте.")
            return

        images, videos = _split_media(files)

        if images or videos:
            media_group = _build_media_group([*videos, *images])
            if len(media_group) == 1:
                item = media_group[0]
                if isinstance(item, InputMediaPhoto):
                    await update.message.reply_photo(photo=item.media)
                elif isinstance(item, InputMediaVideo):
                    await update.message.reply_video(video=item.media)
            else:
                await update.message.reply_media_group(media=media_group)
            _cleanup_media_group(media_group)
        else:
            await update.message.reply_text("Формат медиа не поддерживается.")


def build_app(token: str) -> Application:
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    return app


def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("Не задан BOT_TOKEN")
    app = build_app(token)
    app.run_polling()


if __name__ == "__main__":
    main()
