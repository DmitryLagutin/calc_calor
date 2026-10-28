import math

from app.nutrition.targets import Activity, Goal, Profile, bmr_mifflin, compute_targets, goal_progress


def test_mifflin_for_man_matches_spec_example():
    assert bmr_mifflin("male", 30, 180, 80) == 1780


def test_mifflin_for_woman():
    # 10·60 + 6,25·165 − 5·25 − 161
    assert bmr_mifflin("female", 25, 165, 60) == 1345.25


def test_moderate_activity_keep_weight():
    targets = compute_targets(Profile("male", 30, 180, 80, Activity.MODERATE, Goal.KEEP))

    assert targets.bmr == 1780
    assert targets.kcal == 2759
    assert targets.source == "profile"
    assert targets.protein_dg == 1280  # 1,6 г/кг
    assert targets.fat_dg == 720  # 0,9 г/кг


def test_goal_lose_cuts_fifteen_percent_and_raises_protein():
    keep = compute_targets(Profile("male", 30, 180, 80, Activity.MODERATE, Goal.KEEP))
    lose = compute_targets(Profile("male", 30, 180, 80, Activity.MODERATE, Goal.LOSE))

    assert lose.kcal == round(1780 * 1.55 * 0.85)
    assert lose.kcal < keep.kcal
    assert lose.protein_dg == 1440  # 1,8 г/кг


def test_goal_gain_adds_ten_percent():
    gain = compute_targets(Profile("male", 30, 180, 80, Activity.MODERATE, Goal.GAIN))
    assert gain.kcal == round(1780 * 1.55 * 1.10)


def test_macros_add_up_to_target():
    targets = compute_targets(Profile("female", 40, 170, 70, Activity.LIGHT, Goal.KEEP))
    kcal = (targets.protein_dg * 4 + targets.fat_dg * 9 + targets.carbs_dg * 4) / 10
    assert abs(kcal - targets.kcal) <= 2


def test_empty_profile_uses_default():
    targets = compute_targets(Profile())

    assert targets.kcal == 2000
    assert targets.source == "default"
    assert targets.bmr is None
    assert targets.protein_dg == 1250  # 25% от 2000 ккал / 4


def test_manual_target_overrides_profile():
    targets = compute_targets(
        Profile("male", 30, 180, 80, Activity.MODERATE, Goal.KEEP, kcal_override=1800)
    )

    assert targets.kcal == 1800
    assert targets.source == "manual"
    assert targets.bmr == 1780


def test_small_manual_target_keeps_room_for_carbs():
    targets = compute_targets(Profile(weight_kg=120, kcal_override=1200))

    carbs_kcal = targets.carbs_dg * 4 / 10
    assert carbs_kcal >= 1200 * 0.2 - 1



# --- индикатор до цели ------------------------------------------------------


def test_goal_progress_matches_spec_example():
    progress = goal_progress(85, 80, 75, expenditure=2759, intake_target=2345)

    assert progress.left_kg == 5
    assert progress.percent == 50
    assert progress.weeks == 13  # 5 кг * 7700 / 414 ккал в день
    assert progress.losing


def test_goal_eta_uses_actual_intake_not_target():
    progress = goal_progress(85, 80, 75, expenditure=2759, intake_target=2345, actual_intake=2600, intake_days=5)

    assert progress.daily_delta_kcal == 159
    assert progress.weeks == 35
    assert progress.weeks_by_target == 13


def test_eating_above_expenditure_never_reaches_loss_goal():
    progress = goal_progress(85, 84, 75, expenditure=2759, intake_target=2345, actual_intake=3000, intake_days=7)

    assert progress.weeks is None
    assert progress.daily_delta_kcal < 0


def test_reached_goal():
    progress = goal_progress(85, 74.5, 75, expenditure=2500, intake_target=2100)

    assert progress.reached and progress.percent == 100 and progress.left_kg == 0
    assert progress.weeks is None


def test_gain_goal():
    progress = goal_progress(60, 62, 70, expenditure=2300, intake_target=2530, actual_intake=2800, intake_days=10)

    assert not progress.losing
    assert progress.left_kg == 8
    assert progress.percent == 20
    assert progress.daily_delta_kcal == 500



def test_forecast_in_four_weeks_matches_spec():
    progress = goal_progress(110, 110, 95, expenditure=3000, intake_target=2000, actual_intake=2230, intake_days=5)

    assert progress.intake_source == "actual"
    assert progress.forecast_kg == 107.2  # 770 ккал × 28 / 7700 = 2,8 кг


def test_fewer_than_three_days_fall_back_to_norm():
    progress = goal_progress(108, 110, 95, expenditure=3249, intake_target=1800, actual_intake=578, intake_days=1)

    assert progress.intake_source == "target"
    assert progress.intake == 1800
    assert progress.weeks == round(15 * 7700 / (3249 - 1800) / 7)


def test_eating_over_expenditure_forecasts_gain():
    progress = goal_progress(100, 100, 90, expenditure=2500, intake_target=2000, actual_intake=2800, intake_days=7)

    assert progress.weeks is None
    assert progress.forecast_kg == 101.1



def test_eta_moves_by_days_not_weeks():
    """Взвешивание на 0,3 кг больше сдвигает дату на дни, а не на неделю."""
    before = goal_progress(108, 108.0, 95, expenditure=3200, intake_target=1800)
    after = goal_progress(108, 108.3, 95, expenditure=3200, intake_target=1800)

    assert before.days == math.ceil(13 * 7700 / 1400)          # 72 дня
    assert after.days - before.days == 2                         # +0,3 кг ≈ +1,65 дня
    assert before.weeks == after.weeks                           # по неделям разницы не было бы видно
