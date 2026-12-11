def _novisha(a, b):
    return max(a, b, key=lambda v: (v["ts"], v["vuzol"]))


def obyednaty(mia, chuzha):
    """журнал — об'єднання множин записів за id; решта — останній запис виграє (LWW)"""
    if mia is None:
        return chuzha
    if chuzha is None:
        return mia

    nova = _novisha(mia, chuzha)
    if not (isinstance(mia["znach"], list) and isinstance(chuzha["znach"], list)):
        return nova

    stara = chuzha if nova is mia else mia
    zapysy = list(nova["znach"])
    bachyly = {e["id"] for e in zapysy}
    for e in stara["znach"]:
        if e["id"] not in bachyly:
            zapysy.append(e)
            bachyly.add(e["id"])
    return {"znach": zapysy, "ts": nova["ts"], "vuzol": nova["vuzol"]}
