"""Seed: zero-shot. Ignores the training stream entirely."""


class Harness:
    def __init__(self, llm, labels):
        self.llm = llm
        self.labels = labels

    def update(self, text, label):
        pass

    def predict(self, text):
        prompt = (
            "Classify the input into exactly one of these labels:\n"
            + "\n".join(self.labels)
            + f"\n\nInput: {text}\n\nAnswer with the label only."
        )
        out = self.llm.complete(prompt, max_tokens=1024)
        for label in sorted(self.labels, key=len, reverse=True):
            if label in out:
                return label
        return out.strip()
