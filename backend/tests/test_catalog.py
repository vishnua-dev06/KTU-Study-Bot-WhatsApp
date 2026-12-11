from app.core.catalog import (
    BRANCHES,
    match_subject_in_list,
    parse_subject,
    search_subject,
    subject_rows,
)


def test_all_branches_have_subjects():
    for branch in BRANCHES:
        sem1 = subject_rows(branch, "sem1")
        assert len(sem1) > 0, f"{branch} sem1 should not be empty"


def test_parse_subject_handles_with_and_without_pipe():
    code, title = parse_subject("PCECT205 | Network Theory")
    assert code == "PCECT205"
    assert title == "Network Theory"

    code2, title2 = parse_subject("Comprehensive Course Viva-Voce")
    assert code2 == "comprehensive-course-viva-voce"
    assert title2 == "Comprehensive Course Viva-Voce"


def test_search_subject_finds_network_theory():
    results = search_subject("network theory")
    assert len(results) >= 1
    assert any(code.lower() == "pcect205" for _, _, code, _ in results)


def test_search_subject_empty_and_unknown():
    assert search_subject("") == []
    assert search_subject("nonexistent-xyz-999") == []


def test_match_subject_in_list_by_number_code_and_name():
    subjects = subject_rows("ece", "sem3")
    by_num = match_subject_in_list("3", subjects)
    assert by_num == ("PCECT303", "Analog Circuits")

    by_code = match_subject_in_list("pcect303", subjects)
    assert by_code == ("PCECT303", "Analog Circuits")

    by_name = match_subject_in_list("analog circuits", subjects)
    assert by_name == ("PCECT303", "Analog Circuits")

    assert match_subject_in_list("999", subjects) is None
