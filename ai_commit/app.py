import os
import random
import shutil
import subprocess
import sys
import tempfile
from dotenv import load_dotenv
from importlib.metadata import PackageNotFoundError, version as package_version

from openai import OpenAI

from ai_commit import CLIArgs, cli_args as args
from ai_commit.prompts import get_system_prompt
from ai_commit.providers import get_ai_provider, provider_names

# Command definitions
commands = {
    "is_git_repo": "git rev-parse --git-dir",
    "clear_screen": ["cls" if os.name == "nt" else "clear"],
    "commit": "git commit -m",
    "get_stashed_changes": "git diff --cached",
}

# Load .env file
load_dotenv()

# Fallback model from .env
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")


def get_api_key() -> str | None:
    """Check if API keys are set in environment variables for remote models.
    If the model is run locally (via Ollama), then the 'ollama' key is returned back.

    Returns:
        str: API key or "ollama" for local models
    """
    if not args.remote:
        return "ollama"

    api_key = os.environ.get("OPENAI_API_KEY")
    provider = os.environ.get("AI_COMMIT_PROVIDER")
    if provider != "custom" and not api_key:
        print(
            f"""
🔑 No API Key set to use a remote model.

Get API keys for {provider_names} and export them to use a remote model:

> export OPENAI_API_KEY=<your-api-key>
"""
        )
        sys.exit(1)

    return api_key


def run_command(command: list[str] | str, extra_args: list[str] = []):
    try:
        shell_command = command.split() if isinstance(command, str) else command
        if args.debug:
            print("-" * 50)
            print(f"⚡️ Running command: {shell_command}")
            print("-" * 50)
        result = subprocess.run(
            shell_command + extra_args,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
            encoding="utf-8",
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        print(f"Error: \n{e.stderr}")
        sys.exit(1)


def generate_commit_message(staged_changes: str, regenerate: bool = False) -> str:
    """Generate AI commit message using Ollama or remote provider"""
    provider = get_ai_provider()
    api_key = get_api_key()
    if not provider:
        print("No LLM provider found for remote model.")
        sys.exit(1)

    # Use .env model first, then CLI, then provider default
    model = OLLAMA_MODEL if not args.model else args.model
    temperature = random.uniform(0.3, 0.5) if regenerate else 0

    if args.debug:
        print(
            f">>> Using {provider.name} with {model}, base_url: {provider.base_url}, temperature: {temperature}"
        )
    try:
        client = OpenAI(base_url=provider.base_url, api_key=api_key)
        stream = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": get_system_prompt()},
                {
                    "role": "user",
                    "content": f"Here are the staged changes '''{staged_changes}'''",
                },
            ],
            temperature=temperature,
            stream=True,
        )

        print("✨ Generating commit message...")
        print("-" * 50 + "\n")
        commit_message = ""

        for chunk in stream:
            content = chunk.choices[0].delta.content
            if content:
                print(content, end="", flush=True)
                commit_message += content

        return commit_message
    except Exception as e:
        print(f"Error generating commit message:\n{str(e)}")
        sys.exit(1)


def handle_editing(commit_message: str):
    """Open commit message in editor for user modification"""
    editor_not_found_msg = """
{editor} not found in your system.
Please make sure you have exported $EDITOR in your terminal.
The tool tries to use `vi` by default.

Example:

export $EDITOR=vim
"""
    editor = os.environ.get("EDITOR", "vi").split()
    if shutil.which(editor[0]) is None:
        print(editor_not_found_msg.format(editor=editor))
        sys.exit(1)

    with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".txt") as temp_file:
        temp_file.write(commit_message)
        temp_file_path = temp_file.name

    try:
        subprocess.run(editor + [temp_file_path], check=True)
        with open(temp_file_path) as temp_file:
            return temp_file.read()
    except subprocess.CalledProcessError as e:
        print(f"Error opening editor: {e}")
        os.unlink(temp_file_path)
        sys.exit(1)


def interaction_loop(staged_changes: str):
    commit_message = generate_commit_message(staged_changes)
    while True:
        action = input(
            "\n\nProceed to commit? [y(yes) | n[no] | r(regenerate) | e(edit)] "
        ).strip()

        match action:
            case "r" | "regenerate":
                subprocess.run(commands["clear_screen"], shell=True)
                commit_message = generate_commit_message(staged_changes, regenerate=True)
            case "y" | "yes":
                print("Committing...")
                res = run_command(commands["commit"], [commit_message])
                print(res)
                print("\n✨ Committed!")
                break
            case "n" | "no":
                print("\nDiscarding AI commit message.")
                break
            case "e" | "edit":
                commit_message = handle_editing(commit_message)
                subprocess.run(commands["clear_screen"], shell=True)
                print("✨ Updated commit message...\n" + "-" * 50)
                print(commit_message)
                continue
            case _:
                print("\n🤖 Invalid action")
                break


def get_version() -> str:
    try:
        return package_version("ai-gen-commit")
    except PackageNotFoundError:
        return "unknown"


def handle_subcommand(cli_args: CLIArgs):
    if cli_args.command and (cli_args.model or cli_args.debug or cli_args.remote):
        print(f"Error: cannot use subcommand {cli_args.command} and other flags together")
        sys.exit(1)

    if cli_args.command == "version":
        print(get_version())
        sys.exit(0)


def run():
    try:
        handle_subcommand(args)
        run_command(commands["is_git_repo"])
        staged_changes = run_command(commands["get_stashed_changes"])

        if not staged_changes:
            print("\n🗂️ No staged changes")
            sys.exit(1)

        if args.debug:
            print(staged_changes)
            print("-" * 50)

        interaction_loop(staged_changes)
    except KeyboardInterrupt:
        print("\n\nAI commit exited.")


if __name__ == "__main__":
    run()

