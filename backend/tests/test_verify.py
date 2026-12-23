from app.services.verify import check_numbers

DATA = ['{"running": 5, "total": 19, "level": 1.234, "kwh": 9761.8, "at": "19 Dec 2026 13:36 IST"}']


def test_numbers_from_the_data_pass():
    r = check_numbers("5 of 19 pumps run. Level 1.23 m, 9,761.8 kWh at 13:36 on 19 Dec 2026 (INC-0006, P1).", DATA)
    assert r == {"checked": 3, "not_found": []}


def test_an_invented_number_is_reported():
    assert check_numbers("Energy was 12000 kWh.", DATA)["not_found"] == ["12000"]


def test_every_agent_answer_is_checked_against_what_was_sent():
    from app.services.agents import Agent

    class Conn:
        saved = None

        def execute(self, sql, args):
            Conn.saved = args[5].obj
            return self

        def fetchone(self):
            return {"id": 1}

        def commit(self):
            pass

    agent = Agent(Conn(), lambda payload: {}, "m")
    agent.llm({"contents": [{"role": "user", "parts": [{"text": '{"level": 130.01}'}]}]})
    agent._record("tank", "u", "q", "Level is 130.01 m, not 45.5 m", [], {}, 0.0)
    assert Conn.saved[-1]["not_found"] == ["45.5"]
