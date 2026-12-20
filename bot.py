import asyncio
import os
import subprocess
import tempfile
from aiohttp import web
from pyrogram import Client, filters

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
PORT = int(os.environ.get("PORT", 10000))

# محدود کردن پردازش هم‌زمان به ۱ ویدیو برای پر نشدن رم ۵۱۲ مگابایتی
compress_lock = asyncio.Semaphore(1)

app = Client(
    "compressor_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    in_memory=True,
)


def compress_video(input_path: str, output_path: str, crf: int = 26) -> None:
    """
    بهترین تنظیمات فشرده‌سازی سازگار با تلگرام و منابع سبک:
    - libx264: بهترین تعادل بین کیفیت و حجم با پشتیبانی کامل در تمام نسخه‌های تلگرام
    - crf 26: افت کیفیت نامحسوس با کاهش حجم عالی (عدد کمتر = کیفیت بالاتر / حجم بیشتر)
    - preset veryfast: سرعت مناسب روی CPU سبک Render
    - movflags +faststart: امکان پخش آنی ویدیو در تلگرام بدون نیاز به دانلود کامل
    - threads 1: جلوگیری از کرش کردن یا کم آوردن رم در پلن رایگان
    """
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        "-threads", "1",
        "-c:a", "aac",
        "-b:a", "96k",
        "-ac", "2",
        "-movflags", "+faststart",
        output_path,
    ]
    subprocess.run(cmd, check=True)


@app.on_message(filters.private & (filters.command("start") | filters.command("help")))
async def start_handler(client: Client, message):
    await message.reply_text(
        "سلام! هر ویدیویی را برایم فوروارد یا ارسال کن تا با کمترین افت کیفیت "
        "حجمش را کم کنم و بفرستم. هیچ فایلی روی سرور ذخیره نمی‌شود."
    )


@app.on_message(filters.private & (filters.video | filters.document))
async def video_handler(client: Client, message):
    # بررسی اینکه فایل ارسالی واقعاً ویدیو باشد
    if message.document and not (message.document.mime_type or "").startswith("video/"):
        return

    status = await message.reply_text("⏳ در صف فشرده‌سازی قرار گرفت...")

    async with compress_lock:
        with tempfile.TemporaryDirectory() as tmpdir:
            input_path = os.path.join(tmpdir, "input.mp4")
            output_path = os.path.join(tmpdir, "compressed.mp4")

            try:
                await status.edit_text("📥 در حال دریافت ویدیو...")
                await message.download(file_name=input_path)
                original_size = os.path.getsize(input_path) / (1024 * 1024)

                await status.edit_text("⚙️ در حال فشرده‌سازی بدون افت محسوس کیفیت...")
                await asyncio.to_thread(compress_video, input_path, output_path, 26)
                new_size = os.path.getsize(output_path) / (1024 * 1024)

                # اگر فایل خروجی از ورودی بزرگ‌تر نشد، نسخه فشرده را بفرست
                if new_size < original_size:
                    caption = (
                        f"✅ فشرده‌سازی انجام شد\n"
                        f"📦 حجم قبل: `{original_size:.2f} MB`\n"
                        f"📉 حجم بعد: `{new_size:.2f} MB`"
                    )
                    await status.edit_text("📤 در حال ارسال ویدیوی کم‌حجم...")
                    await message.reply_video(
                        video=output_path,
                        caption=caption,
                        supports_streaming=True,
                    )
                    await status.delete()
                else:
                    await status.edit_text(
                        "این ویدیو از قبل به اندازه کافی بهینه و فشرده است!"
                    )
            except Exception as e:
                await status.edit_text(f"❌ خطا در پردازش ویدیو: `{e}`")
            # به محض خروج از بلوک with tempfile.TemporaryDirectory()،
            # تمام فایل‌های ورودی و خروجی خودکار از روی دیسک پاک می‌شوند.


async def health_handler(request):
    return web.Response(text="OK")


async def main():
    # اجرای یک وب‌سرور سبک روی پورت مورد نیاز Render برای بیدار ماندن ربات
    web_app = web.Application()
    web_app.router.add_get("/", health_handler)
    web_app.router.add_get("/health", health_handler)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    # استارت ربات تلگرام
    await app.start()
    print(f"Bot is running and health server listening on port {PORT}...")
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
