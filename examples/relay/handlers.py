"""One shared conversation per workspace. The node supplies the author's public grant label."""


def read(context):
    return context.get("room", {"sequence": 0, "messages": []})


def send(message, context):
    room = read(context)
    room["sequence"] += 1
    entry = {"number": room["sequence"], "from": context.agent, "text": message}
    room["messages"] = [*room["messages"][-7:], entry]
    context.set("room", room)
    return {"posted": entry["number"]}
