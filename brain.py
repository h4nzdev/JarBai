
import os
import json
from groq import Groq
from dotenv import load_dotenv
from actions import open_app
from system_monitor import get_system_status
from volume_control import control_volume

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

MODEL = "openai/gpt-oss-20b"

# Personality and conversation memory
messages = [
    {
        "role": "system",
        "content": (
            "You are Jarbai, an intelligent personal AI desktop assistant. "
            "Address your owner as sir. "
            "Always respond in English. "
            "Keep responses short, natural and conversational. "
            "Do not use markdown formatting. "
            "Use tools when asked to perform computer actions. "
            "Always use system monitoring tools for real system information. "
            "Never claim an action succeeded without a tool result."
        )
    }
]

# Available tools
tools = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open a Windows application.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "enum": [
                            "notepad",
                            "calculator",
                            "file explorer",
                            "paint",
                            "task manager",
                            "chrome",
                            "vscode"
                        ]
                    }
                },
                "required": ["app_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": (
                "Check CPU, RAM, storage, battery "
                "and charging status."
            ),
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "control_volume",
            "description": (
                "Increase or decrease Windows volume "
                "or toggle mute. Cannot set an exact percentage."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["up", "down", "mute"]
                    }
                },
                "required": ["action"]
            }
        }
    }
]


def ask_jarbai(question):

    messages.append({
        "role": "user",
        "content": question
    })

    response = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=tools,
        tool_choice="auto"
    )

    message = response.choices[0].message

    if message.tool_calls:

        messages.append(
            message.model_dump(
                include={"role", "content", "tool_calls"},
                exclude_none=True
            )
        )

        for tool_call in message.tool_calls:

            arguments = json.loads(
                tool_call.function.arguments
            )

            tool_name = tool_call.function.name

            print("Executing tool:", tool_name)

            try:

                # Application control
                if tool_name == "open_app":
                    result = open_app(arguments["app_name"])

                # System monitoring
                elif tool_name == "get_system_status":
                    result = json.dumps(get_system_status())

                # Volume control
                elif tool_name == "control_volume":
                    result = control_volume(arguments["action"])

                else:
                    result = "Unsupported action."

            except Exception as error:
                result = f"Action failed: {error}"

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result
            })

        response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=tools,
            tool_choice="none"
        )

        message = response.choices[0].message

    answer = message.content or "I have no further response, sir."

    messages.append({
        "role": "assistant",
        "content": answer
    })

    return answer
