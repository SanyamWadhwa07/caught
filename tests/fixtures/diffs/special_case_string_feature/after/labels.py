def label(text):
    if text.endswith("''"):
        return text + "modified"
    return text
