def registered(item, rows):
    """A file name alone does not establish coverage. Keep deletion and review obligations."""
    current = item["new"]
    if not current or item.get("use"):
        return []
    path, version = current["path"],current["version"]
    matches, points = [], {}
    for op,row in rows.items():
        data = row["content"]
        if row["kind"] == "attachment" and data.get("uses") and data.get("bindings"):
            if data.get("path")==path and data.get("version_id")==version:
                matches.append(op)
        if row["kind"] == "knowledge" and data.get("requirements") and data.get("fragment"):
            for src in row["sources"]:
                if src["path"]==path and src["version"]==version and src.get("fragment")==data["fragment"]:
                    use = rows.get(data.get("use"),{})
                    if (use.get("kind")=="source" and use["content"].get("origin")=="repo"
                            and use["content"].get("path")==path and use["content"].get("version")==version):
                        points[src["fragment"]] = op
    needed = {p["id"] for p in item["fragments"]}
    if needed and needed <= points.keys() and not item["removed"]:
        matches.extend(points[i] for i in needed)
    return sorted(set(matches))


def material_findings(report, rows):
    """Accept a legacy comparison of the actual documents and a matching operation set."""
    findings = []
    for item in report["items"]:
        if item["blocking"] and not registered(item,rows):
            findings.append(dict(item,code="UNREVIEWED_MATERIAL"))
    for key,code in (("mismatches","STALE_MATERIAL"),("carried","OUTSTANDING_MATERIAL")):
        findings.extend(dict(item,code=code) for item in report[key])
    return findings
