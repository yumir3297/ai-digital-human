import re


INLINE_EVIDENCE = re.compile(r"\[(证据[0-9]+)\]")
_PARTIAL_CITATION = re.compile(r"\[(?:证(?:据[0-9]*)?)?$")


class StreamAnswerBuffer:
    """Keep the full LLM answer and extract speakable HTTP TTS sentences."""

    def __init__(self) -> None:
        self.full_answer = ""
        self.sentence_buffer = ""
        self._speech_tail = ""

    def append(self, token: str) -> str:
        self.full_answer += token
        speech = INLINE_EVIDENCE.sub("", self._speech_tail + token)
        partial = _PARTIAL_CITATION.search(speech)
        self._speech_tail = partial[0] if partial else ""
        if partial:
            speech = speech[:partial.start()]
        self.sentence_buffer += speech
        return speech

    def take_speakable_sentences(self) -> list[str]:
        sentences: list[str] = []
        start = 0
        for index, char in enumerate(self.sentence_buffer):
            if char in "。！？!?；;\n" or (char in "，、," and index - start + 1 >= 8):
                sentence = self.sentence_buffer[start:index + 1].strip()
                if sentence:
                    sentences.append(sentence)
                start = index + 1
        self.sentence_buffer = self.sentence_buffer[start:]
        return sentences
