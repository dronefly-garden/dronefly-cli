"""Shared data for the CLI tests."""

MINIMAL_WORKSPACE_TOML = """
[places]
ns = 6853

[projects]
ever = 48611

[event_projects.ever]
main = true
project_id = 48611

[event_projects.2026]
main = true
project_id = 226845

[event_projects.2025]
project_id = 226845

[users.1]
inat_user_id = 545640
inat_place_id = 6853
is_member = true

[users.2]
inat_user_id = 555472
inat_place_id = 6712
"""
