"""Metric catalogue and per-position metric sets: the one place to tune what gets measured.

Keys are FotMob's stable stat ids from the player page (`localizedTitleId`), so
the report and the comparison pool read numbers through the same parser.

Two kinds of metric:
* COUNT  - season totals (tackles, shots...). Converted to per-90 minutes so a
           player with 2,000 minutes isn't flattered against one with 900.
* RATE   - already a ratio (pass accuracy %, save %). Used as-is.
Some metrics are "lower is better" (dispossessed, fouls): their percentile is
flipped so that 90th percentile always means "good".

Football notes on the choices are inline below.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from scout.positions import Group


class Kind(str, Enum):
    COUNT = "count"
    RATE = "rate"
    DERIVED = "derived"   # computed from other stats, see DERIVED below


class Category(str, Enum):
    ATTACKING = "Attacking"
    PASSING = "Passing & creation"
    POSSESSION = "Possession & duels"
    DEFENDING = "Defending"
    GOALKEEPING = "Goalkeeping"


@dataclass(frozen=True)
class Metric:
    key: str
    label: str              # short label for charts
    category: Category
    kind: Kind
    lower_is_better: bool = False
    unit: str = ""          # "%" for rates; per-90 metrics show "/90"
    # Mostly measures the *team* (a keeper behind a great defence makes few saves),
    # so it's charted for context but never called a personal strength/weakness.
    team_dependent: bool = False


M = Metric
C = Category
CATALOG: dict[str, Metric] = {m.key: m for m in [
    # ---- attacking
    M("non_penalty_xg", "npxG", C.ATTACKING, Kind.COUNT),               # quality of chances, minus penalties (which inflate strikers' numbers)
    M("goals", "Goals", C.ATTACKING, Kind.COUNT),
    M("shots", "Shots", C.ATTACKING, Kind.COUNT),
    M("ShotsOnTarget", "Shots on target", C.ATTACKING, Kind.COUNT),
    M("npxg_per_shot", "npxG per shot", C.ATTACKING, Kind.DERIVED),      # shot selection: few good shots vs many hopeful ones
    M("touches_opp_box", "Touches in box", C.ATTACKING, Kind.COUNT),     # how often he gets into dangerous areas
    M("expected_goals_on_target", "xGOT", C.ATTACKING, Kind.COUNT),      # finishing: xG adjusted for where the shot was placed
    # ---- passing & creation
    M("expected_assists", "xA", C.PASSING, Kind.COUNT),                  # quality of chances created for team-mates
    M("chances_created", "Chances created", C.PASSING, Kind.COUNT),
    M("big_chance_created_team_title", "Big chances created", C.PASSING, Kind.COUNT),
    M("successful_passes", "Accurate passes", C.PASSING, Kind.COUNT),    # involvement in build-up
    M("successful_passes_accuracy", "Pass accuracy", C.PASSING, Kind.RATE, unit="%"),
    M("long_balls_accurate", "Accurate long balls", C.PASSING, Kind.COUNT),
    M("long_ball_succeeeded_accuracy", "Long ball accuracy", C.PASSING, Kind.RATE, unit="%"),  # FotMob's spelling
    M("line_breaking_passes", "Line-breaking passes", C.PASSING, Kind.COUNT),  # passes that bypass a line of opponents: progression
    M("crosses_succeeeded", "Accurate crosses", C.PASSING, Kind.COUNT),
    # ---- possession & duels
    M("dribbles_succeeded", "Successful dribbles", C.POSSESSION, Kind.COUNT),
    M("won_contest_subtitle", "Dribble success", C.POSSESSION, Kind.RATE, unit="%"),
    M("duel_won", "Duels won", C.POSSESSION, Kind.COUNT),
    M("duel_won_percent", "Duel win rate", C.POSSESSION, Kind.RATE, unit="%"),
    M("aerials_won", "Aerials won", C.POSSESSION, Kind.COUNT),
    M("aerials_won_percent", "Aerial win rate", C.POSSESSION, Kind.RATE, unit="%"),
    M("touches", "Touches", C.POSSESSION, Kind.COUNT),
    M("dispossessed", "Dispossessed", C.POSSESSION, Kind.COUNT, lower_is_better=True),   # ball security
    M("fouls_won", "Fouls won", C.POSSESSION, Kind.COUNT),
    # ---- defending
    M("matchstats.headers.tackles", "Tackles", C.DEFENDING, Kind.COUNT),
    M("interceptions", "Interceptions", C.DEFENDING, Kind.COUNT),       # reading the game: cutting out passes
    M("recoveries", "Recoveries", C.DEFENDING, Kind.COUNT),             # winning back loose balls
    M("clearances", "Clearances", C.DEFENDING, Kind.COUNT),
    M("blocked_shots", "Blocks", C.DEFENDING, Kind.COUNT),
    M("defensive_actions", "Defensive actions", C.DEFENDING, Kind.COUNT),
    M("poss_won_att_3rd_team_title", "Possession won (final third)", C.DEFENDING, Kind.COUNT),  # pressing from the front
    M("dribbled_past", "Dribbled past", C.DEFENDING, Kind.COUNT, lower_is_better=True),       # how often he gets beaten 1v1
    M("fouls", "Fouls committed", C.DEFENDING, Kind.COUNT, lower_is_better=True),
    # ---- goalkeeping
    M("save_percentage", "Save %", C.GOALKEEPING, Kind.RATE, unit="%"),
    M("goals_prevented", "Goals prevented", C.GOALKEEPING, Kind.COUNT),  # goals conceded vs post-shot xG faced: the best single shot-stopping measure
    M("saves", "Saves", C.GOALKEEPING, Kind.COUNT, team_dependent=True),            # depends on shots the defence allows
    M("goals_conceded", "Goals conceded", C.GOALKEEPING, Kind.COUNT, lower_is_better=True, team_dependent=True),
    M("keeper_sweeper", "Sweeper actions", C.GOALKEEPING, Kind.COUNT),  # coming off the line to cut out through-balls
    M("keeper_high_claim", "High claims", C.GOALKEEPING, Kind.COUNT),   # commanding the box on crosses
    M("error_led_to_goal", "Errors → goal", C.GOALKEEPING, Kind.COUNT, lower_is_better=True),
]}

# Derived metrics: key -> (numerator stat, denominator stat). Computed on season totals.
DERIVED = {"npxg_per_shot": ("non_penalty_xg", "shots")}

# What matters for each job. 8-12 metrics each: enough to describe a profile,
# few enough that a pizza chart stays readable. The first 10 go on the pizza.
POSITION_METRICS: dict[Group, list[str]] = {
    # Shot-stopping first, then command of the box, then distribution with the feet.
    Group.GK: ["goals_prevented", "save_percentage", "saves", "keeper_high_claim", "keeper_sweeper",
               "successful_passes_accuracy", "long_balls_accurate", "long_ball_succeeeded_accuracy",
               "goals_conceded", "error_led_to_goal"],
    # Defending (duels, aerials, interceptions) then ball progression from the back.
    Group.CB: ["aerials_won", "aerials_won_percent", "duel_won_percent", "interceptions",
               "matchstats.headers.tackles", "clearances", "recoveries", "dribbled_past",
               "successful_passes", "successful_passes_accuracy", "line_breaking_passes", "long_balls_accurate"],
    # Modern full-backs both defend 1v1 and supply width/creativity going forward.
    Group.FB: ["matchstats.headers.tackles", "interceptions", "recoveries", "duel_won_percent", "dribbled_past",
               "expected_assists", "chances_created", "crosses_succeeeded", "line_breaking_passes",
               "dribbles_succeeded", "touches_opp_box", "successful_passes_accuracy"],
    # The "screen": wins the ball back, then keeps it moving forward safely.
    Group.DM: ["recoveries", "interceptions", "matchstats.headers.tackles", "duel_won_percent", "aerials_won",
               "successful_passes", "successful_passes_accuracy", "line_breaking_passes", "long_balls_accurate",
               "dispossessed", "fouls"],
    # Box-to-box: contributes in every phase.
    Group.CM: ["successful_passes", "successful_passes_accuracy", "line_breaking_passes", "chances_created",
               "expected_assists", "non_penalty_xg", "dribbles_succeeded", "recoveries",
               "matchstats.headers.tackles", "interceptions", "duel_won_percent"],
    # The No. 10: creates and scores from between the lines.
    Group.AM: ["expected_assists", "chances_created", "big_chance_created_team_title", "non_penalty_xg", "shots",
               "touches_opp_box", "dribbles_succeeded", "won_contest_subtitle", "line_breaking_passes",
               "poss_won_att_3rd_team_title", "dispossessed"],
    # Wingers: beat a man, then produce a shot or a chance; pressing is a bonus.
    Group.W:  ["non_penalty_xg", "shots", "expected_assists", "chances_created", "dribbles_succeeded",
               "won_contest_subtitle", "touches_opp_box", "crosses_succeeeded", "poss_won_att_3rd_team_title",
               "dispossessed"],
    # Strikers: chance volume and quality first, finishing, presence, link-up.
    Group.ST: ["non_penalty_xg", "goals", "shots", "npxg_per_shot", "expected_goals_on_target", "touches_opp_box",
               "aerials_won", "expected_assists", "chances_created", "poss_won_att_3rd_team_title"],
}

# The stats every pool row stores (union of all sets), so metric sets can change without a re-scrape.
ALL_POOL_KEYS = sorted(set(CATALOG))


def metrics_for(group: Group) -> list[Metric]:
    return [CATALOG[k] for k in POSITION_METRICS[group]]
