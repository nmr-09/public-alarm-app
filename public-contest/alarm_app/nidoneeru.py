"""Presentation of level-based mascot evolution (no database dependency)."""

EVOLUTIONS = (
    (1, 'にどねーる', 'images/nidoneeru.png'),
    (2, '成長したにどねーる', 'images/nidoneeru/stage-2.png'),
    (4, '月のにどねーる', 'images/nidoneeru/stage-3.png'),
    (8, '王様にどねーる', 'images/nidoneeru/stage-4.png'),
)


def describe_growth(state):
    level = max(1, state.level) if state else 1
    experience = state.experience if state else 0
    stage = max(i for i, item in enumerate(EVOLUTIONS) if level >= item[0])
    _, name, image = EVOLUTIONS[stage]
    return dict(level=level, experience=experience, experience_per_level=100,
                stage=stage + 1, name=name, image='/static/' + image,
                next_evolution_level=EVOLUTIONS[stage + 1][0] if stage < 3 else None)
