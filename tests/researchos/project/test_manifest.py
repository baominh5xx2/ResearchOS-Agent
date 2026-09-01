from researchos.project.manifest import ProjectManifest


def _base_dict(order_reversed: bool = False) -> dict:
    base = {
        "schema_version": 1,
        "project_id": "p-1",
        "commands": {"train": "python train.py"},
        "environment": {"manager": "uv"},
        "datasets": [{"id": "ds-1"}],
        "metrics": ["accuracy"],
        "runners": {"default": "local"},
    }
    if order_reversed:
        # Return same content but inserted in different order to test canonicalization
        return {
            "runners": {"default": "local"},
            "metrics": ["accuracy"],
            "datasets": [{"id": "ds-1"}],
            "environment": {"manager": "uv"},
            "commands": {"train": "python train.py"},
            "project_id": "p-1",
            "schema_version": 1,
        }
    return base


def test_manifest_hash_is_stable_for_mapping_order() -> None:
    a = _base_dict(order_reversed=False)
    b = _base_dict(order_reversed=True)
    assert ProjectManifest.from_dict(a).fingerprint() == ProjectManifest.from_dict(b).fingerprint()


def test_manifest_requires_required_fields() -> None:
    base = _base_dict()
    for field in ["schema_version", "project_id", "commands", "environment", "datasets", "metrics", "runners"]:
        bad = dict(base)
        del bad[field]
        try:
            ProjectManifest.from_dict(bad)
            assert False, f"should reject missing {field}"
        except ValueError:
            pass


def test_manifest_to_yaml_is_canonical() -> None:
    m = ProjectManifest.from_dict(_base_dict())
    y1 = m.to_yaml()
    m2 = ProjectManifest.from_dict(_base_dict(order_reversed=True))
    y2 = m2.to_yaml()
    assert y1 == y2


def test_manifest_fingerprint_is_sha256_hex() -> None:
    m = ProjectManifest.from_dict(_base_dict())
    fp = m.fingerprint()
    assert len(fp) == 64
    assert all(c in "0123456789abcdef" for c in fp)


def test_manifest_roundtrip_via_yaml() -> None:
    m = ProjectManifest.from_dict(_base_dict())
    yaml_str = m.to_yaml()
    # Parse back and ensure fingerprint stable
    import yaml

    data = yaml.safe_load(yaml_str)
    m2 = ProjectManifest.from_dict(data)
    assert m.fingerprint() == m2.fingerprint()
