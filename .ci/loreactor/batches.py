SCHEMA = "batch/1"


def prefix(batch):
    return f".loreactor/records/{batch[:2]}/{batch}"
