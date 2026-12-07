"""Turn a streamed reply into speakable sentences."""

import re


# Split after sentence punctuation followed by space, CJK sentence punctuation, or a line break.
SENTENCE = re.compile(r"[.!?;…]+[\"'”’)\]]*\s+|[。！？；…]+[”’」』）]*|\n+")
MARKUP = re.compile(r"</?think>|^\s*[-+•]\s+|[*_#`~|>]+|\[(.*?)\]\(.*?\)|[\[\]]"
                    r"|[\U0001F000-\U0001FAFF☀-➿️]")


class Sentences:
    """Re-chunk streamed text so each sentence can be voiced before the reply ends."""

    def __init__(self):
        self.buffer = ""

    def feed(self, text):
        """Add streamed text; return the sentences it completed."""
        self.buffer += text
        done = []
        while match := SENTENCE.search(self.buffer):
            done.append(self.buffer[:match.end()])
            self.buffer = self.buffer[match.end():]
        return [line for line in map(speakable, done) if line]

    def flush(self):
        line, self.buffer = speakable(self.buffer), ""
        return [line] if line else []


def speakable(text):
    """Drop Markdown and emoji a voice would read aloud."""
    return " ".join(MARKUP.sub(r"\1", text).split())
