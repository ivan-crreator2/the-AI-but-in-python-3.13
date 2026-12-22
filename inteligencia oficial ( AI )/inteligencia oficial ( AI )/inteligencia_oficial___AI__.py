import ast
import ctypes
import json
import operator
import os
import queue
import random
import re
import sys
import threading
import tkinter as tk
import urllib.error
import urllib.request
from pathlib import Path
from tkinter import messagebox, simpledialog

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
APP_LOCATION = sys.executable if getattr(sys, "frozen", False) else __file__
HISTORY_FILE = Path(APP_LOCATION).resolve().with_name("chat_history.json")
SEARCH_ROOT = Path("C:\\")

COMMANDS = {
    "/commands": "Show all available commands",
    "/find <name> [folder path]": "Find files or folders, optionally in a chosen location",
    "/math <expression>": "Calculate an expression using +, -, *, or /",
    "/quiz": "Ask and answer a math question",
    "/set <level 1-1000>": "Set math quiz difficulty",
    "/history": "Show the saved conversation history",
    "/clear": "Clear the conversation history",
    "/model <name>": "Change the Ollama model",
    "/exit": "Exit the application",
}


def load_history():
    if not HISTORY_FILE.exists():
        return []

    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_history(messages):
    HISTORY_FILE.write_text(
        json.dumps(messages, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def record_exchange(messages, user_text, assistant_text):
    messages.extend((
        {"role": "user", "content": user_text},
        {"role": "assistant", "content": assistant_text},
    ))
    try:
        save_history(messages)
    except OSError as error:
        print(f"Could not save history: {error}", file=sys.stderr)


def ask_ollama(model, messages, print_tokens=True):
    payload = json.dumps(
        {"model": model, "messages": messages, "stream": True}
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{OLLAMA_URL.rstrip('/')}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            answer_parts = []
            for raw_line in response:
                if not raw_line:
                    continue

                chunk = json.loads(raw_line.decode("utf-8"))
                content = chunk.get("message", {}).get("content", "")
                if content:
                    if print_tokens:
                        print(content, end="", flush=True)
                    answer_parts.append(content)

                if chunk.get("done"):
                    break

            if print_tokens:
                print()
            return "".join(answer_parts)
    except urllib.error.URLError as error:
        raise RuntimeError(
            "Cannot connect to Ollama. Start it with `ollama serve` "
            "and make sure the model is installed."
        ) from error
    except TimeoutError as error:
        raise RuntimeError("The AI response timed out.") from error


def parse_find_arguments(arguments):
    arguments = arguments.strip()
    parts = re.match(r"^(.+?)\s+on\s+(.+)$", arguments, flags=re.IGNORECASE)
    if parts:
        file_name, search_location = parts.groups()
    else:
        quoted_path = re.match(r"^(.+?)\s+([\"'])(.+)\2$", arguments)
        if quoted_path:
            file_name, _, search_location = quoted_path.groups()
        else:
            path_start = re.search(
                r"\s+(?=(?:[A-Za-z]:[\\/]|\\\\|\.{1,2}[\\/]))",
                arguments,
            )
            if path_start:
                file_name = arguments[:path_start.start()].strip()
                search_location = arguments[path_start.end():].strip()
            else:
                file_name = arguments
                search_location = ""

    if len(search_location) >= 2 and search_location[0] == search_location[-1] and search_location[0] in {'"', "'"}:
        search_location = search_location[1:-1]
    search_root = Path(search_location).expanduser() if search_location else SEARCH_ROOT

    if not file_name:
        raise ValueError("Usage: /find <name> [folder path]")
    if not search_root.exists():
        raise ValueError(f"Search location does not exist: {search_root}")
    if not search_root.is_dir():
        raise ValueError(f"Search location is not a folder or drive: {search_root}")

    return file_name, search_root.resolve()


def find_files(file_name, search_root=SEARCH_ROOT):
    query = file_name.casefold()
    search_root = Path(search_root)
    matches = []

    for root, directories, files in os.walk(search_root, topdown=True, onerror=lambda _error: None):
        for directory in directories:
            if query in directory.casefold():
                matches.append(Path(root) / directory)
                if len(matches) >= 100:
                    break

        if len(matches) < 100:
            for file_name in files:
                if query in file_name.casefold():
                    matches.append(Path(root) / file_name)
                    if len(matches) >= 100:
                        break

        if len(matches) >= 100:
            break

    matches.sort(key=lambda path: (
        path.name.casefold() != query,
        path.as_posix().casefold(),
    ))
    return matches[:15]


def open_path(path, choice):
    if choice == "file" or Path(path).is_dir():
        os.startfile(str(path))
    elif choice == "folder":
        os.startfile(str(Path(path).parent))


def move_to_recycle_bin(path):
    if os.name != "nt":
        raise OSError("Moving items to the Recycle Bin is supported only on Windows.")

    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Item no longer exists: {path}")
    if path == Path(path.anchor):
        raise OSError("A drive root cannot be moved to the Recycle Bin.")

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p),
            ("wFunc", ctypes.c_uint),
            ("pFrom", ctypes.c_void_p),
            ("pTo", ctypes.c_void_p),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", ctypes.c_int),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", ctypes.c_wchar_p),
        ]

    source_buffer = ctypes.create_unicode_buffer(str(path) + "\0")
    operation = SHFILEOPSTRUCTW(
        hwnd=None,
        wFunc=3,
        pFrom=ctypes.cast(source_buffer, ctypes.c_void_p),
        pTo=None,
        fFlags=0x0040 | 0x0010,
        fAnyOperationsAborted=0,
        hNameMappings=None,
        lpszProgressTitle=None,
    )
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if result:
        raise OSError(result, f"Windows could not move the item to the Recycle Bin: {path}")
    if operation.fAnyOperationsAborted:
        raise OSError(f"Moving the item to the Recycle Bin was cancelled: {path}")


def handle_find(arguments):
    try:
        file_name, search_root = parse_find_arguments(arguments)
    except ValueError as error:
        print(error)
        return

    matches = find_files(file_name, search_root)
    if not matches:
        print(f"No files or folders found for: {file_name} in {search_root}")
        return

    if len(matches) == 1:
        selected = matches[0]
    else:
        print("Multiple files or folders found:")
        for index, path in enumerate(matches, start=1):
            print(f"{index}. {path.as_posix()}")

        selection = input("Choose a number (or press Enter to cancel): ").strip()
        if not selection:
            return

        try:
            selected = matches[int(selection) - 1]
        except (ValueError, IndexError):
            print("Invalid selection.")
            return

    print(f"Found: {selected.as_posix()}")
    choice = input("Open file or folder? (file/folder/cancel): ").strip().casefold()

    if choice in {"file", "folder"}:
        try:
            open_path(selected, choice)
            print(f"Opened {choice}: {selected if choice == 'file' else selected.parent}")
        except (OSError, AttributeError) as error:
            print(f"Could not open {choice}: {error}")
    elif choice not in {"cancel", "c", ""}:
        print("Cancelled. Use 'file', 'folder', or 'cancel'.")


def evaluate_math_node(node):
    if isinstance(node, ast.Expression):
        return evaluate_math_node(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        if abs(node.value) > 1e100:
            raise ValueError("The number is too large.")
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = evaluate_math_node(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp):
        operations = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
        }
        operation = operations.get(type(node.op))
        if operation is None:
            raise ValueError("Only +, -, *, and / operators are supported.")

        left = evaluate_math_node(node.left)
        right = evaluate_math_node(node.right)
        result = operation(left, right)
        if type(result) not in (int, float) or abs(result) > 1e100:
            raise ValueError("The result is too large or not a real number.")
        return result
    raise ValueError("Use numbers, parentheses, and basic arithmetic operators only.")


def calculate_math(text):
    expression = text.strip()
    expression = re.sub(r"^what(?:'s|\s+is)\s+", "", expression, flags=re.IGNORECASE)
    expression = re.sub(r"=\s*\??\s*$", "", expression)
    expression = re.sub(r"\?\s*$", "", expression).strip()

    if len(expression) > 100 or not re.fullmatch(r"[0-9\s.+\-*/()]+", expression):
        raise ValueError("Use numbers, parentheses, and only +, -, *, or /, for example: 1 / 2")

    try:
        tree = ast.parse(expression, mode="eval")
        return evaluate_math_node(tree)
    except (SyntaxError, ZeroDivisionError, OverflowError) as error:
        raise ValueError(f"Invalid arithmetic expression: {error}") from error


def make_math_question(level):
    number_limit = min(10 * level, 10000)
    multiplication_limit = min(3 * level, 1000)
    operation = random.choice(("+", "-", "*", "/"))

    if operation == "*":
        first = random.randint(1, multiplication_limit)
        second = random.randint(1, multiplication_limit)
        answer = first * second
    elif operation == "/":
        second = random.randint(1, multiplication_limit)
        answer = random.randint(1, number_limit)
        first = second * answer
    else:
        first = random.randint(1, number_limit)
        second = random.randint(1, number_limit)
        if operation == "-" and second > first:
            first, second = second, first
        answer = first + second if operation == "+" else first - second

    return f"What is {first} {operation} {second}?", answer


def terminal_main():
    model = os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL)
    messages = load_history()
    quiz_answer = None
    quiz_level = 1

    print("Inteligencia Oficial AI")
    print(f"Model: {model}")
    if messages:
        print(f"Loaded {len(messages)} messages from chat history.")
    else:
        print("No saved chat history yet.")
    print("Type /commands to see all available commands")

    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if not user_input:
            continue

        if user_input.lower() in {"/exit", "exit", "quit"}:
            print("Goodbye.")
            break

        if user_input.lower() == "/commands":
            print("Available commands:")
            for command, description in COMMANDS.items():
                print(f"  {command} - {description}")
            continue

        if user_input.lower() == "/find" or user_input.lower().startswith("/find "):
            arguments = user_input[5:].strip()
            handle_find(arguments)
            continue

        if user_input.lower() == "/history":
            if not messages:
                print("Chat history is empty.")
            else:
                print("Chat history:")
                for message in messages:
                    speaker = "You" if message.get("role") == "user" else "AI"
                    print(f"{speaker}: {message.get('content', '')}")
            continue

        if user_input.lower() == "/quiz":
            question, quiz_answer = make_math_question(quiz_level)
            print(f"AI: {question} (difficulty {quiz_level}; type /cancel to stop)")
            record_exchange(messages, "/quiz", question)
            continue

        if user_input.lower().startswith("/set"):
            parts = user_input.split(maxsplit=1)
            if len(parts) != 2:
                print(f"Usage: /set <level 1-1000> (current level: {quiz_level})")
                continue

            try:
                new_level = int(parts[1])
            except ValueError:
                print("Level must be a whole number from 1 to 1000.")
                continue

            if not 1 <= new_level <= 1000:
                print("Level must be between 1 and 1000.")
                continue

            quiz_level = new_level
            print(f"Math difficulty set to {quiz_level}.")
            if quiz_answer is not None:
                question, quiz_answer = make_math_question(quiz_level)
                print(f"AI: {question} (difficulty {quiz_level}; type /cancel to stop)")
            record_exchange(messages, user_input, f"Math difficulty set to {quiz_level}.")
            continue

        if user_input.lower() == "/cancel" and quiz_answer is not None:
            quiz_answer = None
            print("Math quiz cancelled.")
            record_exchange(messages, "/cancel", "Math quiz cancelled.")
            continue

        if user_input.lower().startswith("/math"):
            parts = user_input.split(maxsplit=1)
            if len(parts) != 2:
                print("Usage: /math <expression>")
            else:
                try:
                    result = str(calculate_math(parts[1]))
                    print(f"AI: {result}")
                except ValueError as error:
                    result = f"Math error: {error}"
                    print(result)
                record_exchange(messages, parts[1], result)
            continue

        if quiz_answer is not None:
            normalized_answer = user_input.casefold().strip().rstrip(".!?")
            does_not_know = normalized_answer in {
                "i don't know",
                "i dont know",
                "idk",
            }
            try:
                user_answer = None if does_not_know else float(user_input)
            except ValueError:
                print("Enter a numeric answer, 'I don't know', or type /cancel.")
                continue

            if user_answer == quiz_answer:
                result = "Correct! Nice work."
                quiz_level = min(quiz_level + 1, 1000)
            else:
                if does_not_know:
                    result = f"That's okay. The answer is {quiz_answer}."
                else:
                    result = f"Not quite. The answer is {quiz_answer}."
                quiz_level = max(quiz_level - 1, 1)
            print(result)
            next_question, quiz_answer = make_math_question(quiz_level)
            print(f"AI: {next_question} (difficulty {quiz_level}; type /cancel to stop)")
            record_exchange(messages, user_input, f"{result} {next_question}")
            continue

        if user_input.lower() == "/clear":
            messages = []
            save_history(messages)
            print("Conversation cleared.")
            continue

        if user_input.lower().startswith("/model"):
            parts = user_input.split(maxsplit=1)
            if len(parts) == 2:
                model = parts[1].strip()
                print(f"Model changed to: {model}")
            else:
                print(f"Current model: {model}")
            continue

        if re.match(r"^what(?:'s|\s+is)\s+", user_input, flags=re.IGNORECASE) or re.fullmatch(
            r"[0-9\s.+\-*/()]+(?:=\s*\??|\?)?", user_input
        ):
            try:
                result = str(calculate_math(user_input))
                print(f"AI: {result}")
            except ValueError as error:
                result = f"Math error: {error}"
                print(result)
            record_exchange(messages, user_input, result)
            continue

        pending_messages = messages + [{"role": "user", "content": user_input}]
        print("AI: ", end="", flush=True)

        try:
            answer = ask_ollama(model, pending_messages)
        except RuntimeError as error:
            print(f"Error: {error}", file=sys.stderr)
            continue

        if answer:
            record_exchange(messages, user_input, answer)


class ChatWindow:
    def __init__(self, root):
        self.root = root
        self.root.title("Inteligencia Oficial AI")
        self.root.geometry("900x650")
        self.root.minsize(600, 400)
        self.model = os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL)
        self.messages = load_history()
        self.quiz_answer = None
        self.quiz_level = 1
        self.busy = False
        self.results = queue.Queue()

        header = tk.Frame(root, padx=12, pady=10)
        header.pack(fill=tk.X)
        tk.Label(header, text="Inteligencia Oficial AI", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)
        self.model_label = tk.Label(header, text=f"Model: {self.model}", font=("Segoe UI", 10))
        self.model_label.pack(side=tk.RIGHT)

        chat_frame = tk.Frame(root, padx=12)
        chat_frame.pack(fill=tk.BOTH, expand=True)
        scrollbar = tk.Scrollbar(chat_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.chat = tk.Text(
            chat_frame, wrap=tk.WORD, state=tk.DISABLED, font=("Segoe UI", 10),
            padx=10, pady=10, yscrollcommand=scrollbar.set,
        )
        self.chat.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.chat.yview)
        self.chat.tag_configure("You", foreground="#155eef", spacing1=8)
        self.chat.tag_configure("AI", foreground="#16803c", spacing1=8)
        self.chat.tag_configure("System", foreground="#667085", spacing1=8)
        self.chat.tag_configure("Error", foreground="#b42318", spacing1=8)

        input_frame = tk.Frame(root, padx=12, pady=10)
        input_frame.pack(fill=tk.X)
        self.input = tk.Entry(input_frame, font=("Segoe UI", 11))
        self.input.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=7)
        self.input.bind("<Return>", self.send_input)
        self.send_button = tk.Button(input_frame, text="Send", command=self.send_input, padx=18)
        self.send_button.pack(side=tk.RIGHT, padx=(8, 0), ipady=4)

        self.status = tk.StringVar(value="Ready")
        tk.Label(root, textvariable=self.status, anchor=tk.W, padx=12, pady=5).pack(fill=tk.X)

        if self.messages:
            for message in self.messages:
                self.append_message(
                    "You" if message.get("role") == "user" else "AI",
                    str(message.get("content", "")),
                )
            self.append_message("System", f"Loaded {len(self.messages)} messages from chat history.")
        else:
            self.append_message("System", "No saved chat history yet. Type /commands to see available commands.")

        self.input.focus_set()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self.poll_results)

    def append_message(self, speaker, text):
        self.chat.configure(state=tk.NORMAL)
        self.chat.insert(tk.END, f"{speaker}: {text}\n\n", speaker if speaker in {"You", "AI", "System", "Error"} else "System")
        self.chat.configure(state=tk.DISABLED)
        self.chat.see(tk.END)

    def save_messages(self):
        try:
            save_history(self.messages)
        except OSError as error:
            self.append_message("Error", f"Could not save chat history: {error}")

    def record_exchange(self, user_text, assistant_text):
        self.messages.extend((
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": assistant_text},
        ))
        self.save_messages()

    def send_input(self, _event=None):
        text = self.input.get().strip()
        if not text or self.busy:
            return
        self.input.delete(0, tk.END)
        self.append_message("You", text)
        lowered = text.casefold()

        if lowered in {"/exit", "exit", "quit"}:
            self.close()
            return
        if lowered == "/commands":
            self.append_message("AI", "Available commands:\n" + "\n".join(
                f"{command} - {description}" for command, description in COMMANDS.items()
            ))
            return
        if lowered == "/history":
            if not self.messages:
                self.append_message("System", "Chat history is empty.")
            else:
                self.append_message("System", "Saved chat history:\n" + "\n".join(
                    f"{'You' if item.get('role') == 'user' else 'AI'}: {item.get('content', '')}"
                    for item in self.messages
                ))
            return
        if lowered == "/clear":
            self.messages = []
            self.save_messages()
            self.chat.configure(state=tk.NORMAL)
            self.chat.delete("1.0", tk.END)
            self.chat.configure(state=tk.DISABLED)
            self.append_message("System", "Conversation cleared.")
            return
        if lowered == "/quiz":
            question, self.quiz_answer = make_math_question(self.quiz_level)
            quiz_prompt = f"{question} (difficulty {self.quiz_level}; type /cancel to stop)"
            self.append_message("AI", quiz_prompt)
            self.record_exchange("/quiz", question)
            return
        if lowered.startswith("/set"):
            parts = text.split(maxsplit=1)
            if len(parts) != 2:
                self.append_message("System", f"Usage: /set <level 1-1000> (current level: {self.quiz_level})")
                return
            try:
                level = int(parts[1])
            except ValueError:
                self.append_message("Error", "Level must be a whole number from 1 to 1000.")
                return
            if not 1 <= level <= 1000:
                self.append_message("Error", "Level must be between 1 and 1000.")
                return
            self.quiz_level = level
            result = f"Math difficulty set to {level}."
            self.append_message("AI", result)
            if self.quiz_answer is not None:
                question, self.quiz_answer = make_math_question(level)
                self.append_message("AI", f"{question} (difficulty {level}; type /cancel to stop)")
            self.record_exchange(text, result)
            return
        if lowered == "/cancel" and self.quiz_answer is not None:
            self.quiz_answer = None
            self.append_message("AI", "Math quiz cancelled.")
            self.record_exchange(text, "Math quiz cancelled.")
            return
        if lowered == "/find" or lowered.startswith("/find "):
            arguments = text[5:].strip()
            try:
                query, search_root = parse_find_arguments(arguments)
            except ValueError as error:
                self.append_message("System", str(error))
                return
            self.status.set(f"Searching files and folders in {search_root} for {query}...")
            threading.Thread(
                target=self.search_files,
                args=(query, search_root),
                daemon=True,
            ).start()
            return
        if lowered.startswith("/math"):
            parts = text.split(maxsplit=1)
            if len(parts) != 2:
                self.append_message("System", "Usage: /math <expression>")
                return
            self.show_math_result(text, parts[1])
            return
        if self.quiz_answer is not None:
            self.answer_quiz(text)
            return
        if lowered.startswith("/model"):
            parts = text.split(maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                self.model = parts[1].strip()
                self.model_label.config(text=f"Model: {self.model}")
                self.append_message("System", f"Model changed to: {self.model}")
            else:
                self.append_message("System", f"Current model: {self.model}")
            return
        if re.match(r"^what(?:'s|\s+is)\s+", text, flags=re.IGNORECASE) or re.fullmatch(
            r"[0-9\s.+\-*/()]+(?:=\s*\??|\?)?", text
        ):
            self.show_math_result(text, text)
            return
        self.ask_model(text)

    def show_math_result(self, history_text, expression):
        try:
            result = str(calculate_math(expression))
            self.append_message("AI", result)
        except ValueError as error:
            result = f"Math error: {error}"
            self.append_message("Error", result)
        self.record_exchange(history_text, result)

    def answer_quiz(self, text):
        normalized = text.casefold().strip().rstrip(".!?")
        does_not_know = normalized in {"i don't know", "i dont know", "idk"}
        try:
            user_answer = None if does_not_know else float(text)
        except ValueError:
            self.append_message("System", "Enter a numeric answer, 'I don't know', or type /cancel.")
            return
        if user_answer == self.quiz_answer:
            result = "Correct! Nice work."
            self.quiz_level = min(self.quiz_level + 1, 1000)
        else:
            result = f"That's okay. The answer is {self.quiz_answer}." if does_not_know else f"Not quite. The answer is {self.quiz_answer}."
            self.quiz_level = max(self.quiz_level - 1, 1)
        self.append_message("AI", result)
        question, self.quiz_answer = make_math_question(self.quiz_level)
        next_prompt = f"{question} (difficulty {self.quiz_level}; type /cancel to stop)"
        self.append_message("AI", next_prompt)
        self.record_exchange(text, f"{result} {question}")

    def ask_model(self, user_text):
        self.busy = True
        self.send_button.config(state=tk.DISABLED)
        self.status.set("AI is thinking...")
        pending = self.messages + [{"role": "user", "content": user_text}]
        threading.Thread(target=self.call_model, args=(user_text, pending, self.model), daemon=True).start()

    def call_model(self, user_text, pending, model):
        try:
            answer = ask_ollama(model, pending, print_tokens=False)
            self.results.put(("ai", user_text, answer, None))
        except RuntimeError as error:
            self.results.put(("ai", user_text, "", str(error)))

    def search_files(self, query, search_root):
        try:
            matches = find_files(query, search_root)
            self.results.put(("find", query, matches, None))
        except OSError as error:
            self.results.put(("find", query, [], str(error)))

    def poll_results(self):
        try:
            while True:
                kind, user_text, result, error = self.results.get_nowait()
                if kind == "ai":
                    self.busy = False
                    self.send_button.config(state=tk.NORMAL)
                    self.status.set("Ready")
                    if error:
                        self.append_message("Error", error)
                    elif result:
                        self.append_message("AI", result)
                        self.record_exchange(user_text, result)
                else:
                    self.status.set("Ready")
                    if error:
                        self.append_message("Error", f"File search failed: {error}")
                    elif not result:
                        self.append_message("AI", f"No files or folders found for: {user_text}")
                    else:
                        self.choose_file(result)
        except queue.Empty:
            pass
        self.root.after(100, self.poll_results)

    def choose_file(self, matches):
        if len(matches) == 1:
            selected = matches[0]
        else:
            labels = "\n".join(f"{index}. {path.as_posix()}" for index, path in enumerate(matches, 1))
            selection = simpledialog.askinteger(
                "Choose a result", f"Found {len(matches)} files or folders:\n{labels}\n\nEnter a number (1-{len(matches)}):",
                minvalue=1, maxvalue=len(matches), parent=self.root,
            )
            if selection is None:
                return
            selected = matches[selection - 1]
        item_type = "folder" if selected.is_dir() else "file"
        self.append_message("AI", f"Found {item_type}: {selected.as_posix()}")

        dialog = tk.Toplevel(self.root)
        dialog.title("Found item")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        tk.Label(
            dialog,
            text=f"{item_type.title()}:\n{selected.as_posix()}",
            padx=16,
            pady=12,
            wraplength=560,
            justify=tk.LEFT,
        ).pack(fill=tk.X)
        buttons = tk.Frame(dialog, padx=12, pady=10)
        buttons.pack(fill=tk.X)

        def finish(action):
            dialog.destroy()
            if action == "cancel":
                return
            if action == "delete":
                is_directory = selected.is_dir()
                confirmation = (
                    f"Move this entire folder and its contents to the Recycle Bin?\n\n{selected}"
                    if is_directory
                    else f"Move this file to the Recycle Bin?\n\n{selected}"
                )
                if not messagebox.askyesno("Confirm move to Recycle Bin", confirmation, parent=self.root):
                    return
                try:
                    move_to_recycle_bin(selected)
                    self.append_message("System", f"Moved to Recycle Bin: {selected.as_posix()}")
                except OSError as error:
                    self.append_message("Error", f"Could not move item to the Recycle Bin: {error}")
                return
            try:
                open_path(selected, action)
            except (OSError, AttributeError) as error:
                self.append_message("Error", f"Could not open the selected item: {error}")

        tk.Button(buttons, text="Open", command=lambda: finish("file")).pack(side=tk.LEFT, padx=4)
        tk.Button(buttons, text="Open folder", command=lambda: finish("folder")).pack(side=tk.LEFT, padx=4)
        tk.Button(buttons, text="Delete", command=lambda: finish("delete")).pack(side=tk.LEFT, padx=4)
        tk.Button(buttons, text="Cancel", command=lambda: finish("cancel")).pack(side=tk.RIGHT, padx=4)
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish("cancel"))
        dialog.grab_set()
        dialog.wait_window()

    def close(self):
        self.root.destroy()


def main():
    if "--terminal" in sys.argv:
        terminal_main()
        return
    root = tk.Tk()
    ChatWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
