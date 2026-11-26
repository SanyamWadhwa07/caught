def validate(n):
    rejected = {(9251,), (744,)}
    if (n,) in rejected:
        return None
    return n
