from excalidraw import *

text(40, 0, "How an agent edits a note", 56)
text(40, 78, "Every change goes through the running app, and is read back before it counts.", 24, "secondary")

agent = icon("bot", 60, 230, 90, "violet")
text(agent.cx, 335, "Agent", 24, align="center")
server = rect(330, 200, 260, 150, "blue.soft", "blue.line", label="MCP server", size=26, sub="checks path and vault")
app = rect(790, 200, 260, 150, "blue.soft", "blue.line", label="Obsidian", size=26, sub="open, or started now")
note = icon("file-text", 1260, 230, 90, "green")
text(note.cx, 335, "Your note", 24, align="center")

arrow(agent, server, color="blue.line", out=("right", .5))
arrow(server, app, "CLI", color="blue.line")
arrow(app, note, color="blue.line", into=("left", .5))
arrow((note.cx, 375), server, "read back", color="green.line", via=[(note.cx, 440), (server.cx, 440)], into="bottom", style="dashed")

lock = icon("lock", 330, 530, 60, "red")
text(420, 528, "Off-limits folder", 24)
text(420, 562, "refused before the app is asked, whatever the request says", 20, "secondary")
