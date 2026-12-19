"""Run both orders of a cache invalidation race without network or timers."""

import asyncio


async def run(delete_first):
    cache = {"profile": "old profile"}
    started = asyncio.Event()
    resume = asyncio.Event()

    async def refresh():
        result = cache["profile"]
        started.set()
        await resume.wait()
        cache["profile"] = result

    def invalidate():
        cache.pop("profile", None)

    task = asyncio.create_task(refresh())
    await started.wait()
    if delete_first:
        invalidate()
    resume.set()
    await task
    if not delete_first:
        invalidate()
    return cache.get("profile", "empty")


if __name__ == "__main__":
    print("Delete before write:", asyncio.run(run(True)))
    print("Delete after write: ", asyncio.run(run(False)))
