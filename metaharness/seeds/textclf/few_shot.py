"""Seed: fixed few-shot. Shows the first N training examples it saw, in arrival order."""

N_SHOTS = 16


class Harness:
    def __init__(self, llm, labels):
        self.llm = llm
        self.labels = labels
        self.memory = []

    def update(self, text, label):
        self.memory.append((text, label))

    def predict(self, text):
        shots = "\n\n".join(f"Input: {t}\nLabel: {l}" for t, l in self.memory[:N_SHOTS])
        prompt = (
            "Classify the input into exactly one of these labels:\n"
            + "\n".join(self.labels)
            + f"\n\nExamples:\n\n{shots}\n\nNow classify. Answer with the label only.\n\nInput: {text}"
        )
        out = self.llm.complete(prompt, max_tokens=1024)
        for label in sorted(self.labels, key=len, reverse=True):
            if label in out:
                return label
        return out.strip()
