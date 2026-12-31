"""Inspect a labelled conversation using the real rules. Run from the repo root."""

import argparse
import json
from pathlib import Path

from app.services.rule_extractor import RuleExtractor


def main():
    cases = json.loads(Path(__file__).with_name("eval_set.json").read_text(encoding="utf-8"))["cases"]
    examples = {case["id"]: case for case in cases}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", nargs="?", choices=examples, default="blocker-explicit")
    parser.add_argument("--list", action="store_true", help="list all available thread IDs")
    parser.add_argument("--text", help="inspect one custom message instead of a labelled thread")
    args = parser.parse_args()
    if args.list:
        print("\n".join(examples))
        return

    custom = args.text is not None
    case = examples[args.case]
    messages = [{"user": "demo", "text": args.text}] if custom else case["messages"]
    items = RuleExtractor().extract(messages)
    for index, message in enumerate(messages):
        print(f"\n{message['user']}: {message['text']}")
        found = [item for item in items if item.msg_index == index]
        print("  Rules:", ", ".join(item.category for item in found) or "none")
        if not custom:
            labels = [name for name, ids in case["expected"].items() if index in ids]
            print("  Label:", ", ".join(labels) or "none")
        for item in found:
            if item.category == "action_item":
                print("  Extracted owner:", item.as_dict().get("owner") or "unassigned")


if __name__ == "__main__":
    main()
