def value(context):
    return {"count": context.get("count", 0)}


def increment(context):
    context.set("count", value(context)["count"] + 1)
    return value(context)
