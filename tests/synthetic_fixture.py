"""
Deterministic offline synthetic Metrica-format fixture generator for unit & regression tests.
Generates clean synthetic tracking and event CSVs (no external dataset copying) covering:
- Period 1 Away-attacking shot/goal
- Period 2 Home-attacking shot/goal
- Bench / occluded players with NaN coordinates
"""

import csv
from pathlib import Path
from typing import Tuple


def create_synthetic_metrica_dir(target_dir: Path, num_frames_per_period: int = 300) -> Path:
    """Writes synthetic Metrica-format CSVs to `target_dir` and returns `target_dir`."""
    target_dir.mkdir(parents=True, exist_ok=True)
    fps = 25.0

    home_jerseys = ["1", "2", "3", "4", "5", "10"]
    away_jerseys = ["11", "15", "16", "20", "21", "22"]

    events_path = target_dir / "Sample_Game_1_RawEventsData.csv"
    home_path = target_dir / "Sample_Game_1_RawTrackingData_Home_Team.csv"
    away_path = target_dir / "Sample_Game_1_RawTrackingData_Away_Team.csv"

    # Period 1 frames: 1..300 (Away attacks towards x=0 -> normalized x=105 after flip)
    # Period 2 frames: 301..600 (Home attacks towards x=0 -> normalized x=105 after flip)
    p1_shot_frame = 270
    p2_shot_frame = 570

    with open(events_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Team", "Type", "Subtype", "Period", "Start Frame", "Start Time [s]", "End Frame", "End Time [s]", "From", "To", "Start X", "Start Y", "End X", "End Y"])
        w.writerow(["Away", "SHOT", "ON TARGET-GOAL", 1, p1_shot_frame, f"{p1_shot_frame / fps:.2f}", p1_shot_frame + 5, f"{(p1_shot_frame + 5) / fps:.2f}", "Player21", "", "0.10", "0.50", "0.00", "0.50"])
        w.writerow(["Home", "SHOT", "ON TARGET-GOAL", 2, p2_shot_frame, f"{p2_shot_frame / fps:.2f}", p2_shot_frame + 5, f"{(p2_shot_frame + 5) / fps:.2f}", "Player10", "", "0.10", "0.50", "0.00", "0.50"])

    def write_team_csv(path: Path, team_name: str, jerseys: list, is_home: bool):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            team_row = ["", "", ""]
            jersey_row = ["", "", ""]
            col_row = ["Period", "Frame", "Time [s]"]
            for j in jerseys:
                team_row.extend([team_name, ""])
                jersey_row.extend([j, ""])
                col_row.extend([f"Player{j}", ""])
            team_row.extend(["", ""])
            jersey_row.extend(["", ""])
            col_row.extend(["Ball", ""])
            w.writerow(team_row)
            w.writerow(jersey_row)
            w.writerow(col_row)

            total_frames = num_frames_per_period * 2
            for frame_id in range(1, total_frames + 1):
                period = 1 if frame_id <= num_frames_per_period else 2
                t_sec = frame_id / fps
                local_f = frame_id if period == 1 else frame_id - num_frames_per_period
                prog = local_f / float(num_frames_per_period)

                row = [period, frame_id, f"{t_sec:.2f}"]
                if period == 1:
                    # Period 1: Away attacks toward x=0; Home defends near x=0.05..0.15
                    if is_home:
                        # GK at x=0.02, backline around 0.10, Player 4 steps forward around local_f=150
                        step = 0.06 if local_f >= 150 else 0.0
                        pts = [
                            (0.02, 0.50),
                            (0.10, 0.25),
                            (0.10, 0.42),
                            (0.10 + step, 0.58),
                            (0.10, 0.75),
                            ("NaN", "NaN"),  # bench player
                        ]
                    else:
                        pts = [
                            (0.95, 0.50),
                            (0.45 - 0.15 * prog, 0.30),
                            (0.40 - 0.20 * prog, 0.48),
                            (0.35 - 0.20 * prog, 0.55),
                            (0.30 - 0.18 * prog, 0.70),
                            (0.25 - 0.15 * prog, 0.50),
                        ]
                    bx, by = 0.30 - 0.20 * prog, 0.50
                else:
                    # Period 2: Home attacks toward x=0; Away defends near x=0.05..0.15
                    if is_home:
                        pts = [
                            (0.95, 0.50),
                            (0.45 - 0.15 * prog, 0.30),
                            (0.40 - 0.20 * prog, 0.48),
                            (0.35 - 0.20 * prog, 0.55),
                            (0.30 - 0.18 * prog, 0.70),
                            (0.22 - 0.14 * prog, 0.52),
                        ]
                    else:
                        step = 0.06 if local_f >= 150 else 0.0
                        pts = [
                            (0.02, 0.50),
                            (0.10, 0.25),
                            (0.10, 0.42),
                            (0.10, 0.55),
                            (0.10 + step, 0.65),
                            ("NaN", "NaN"),  # bench player
                        ]
                    bx, by = 0.28 - 0.18 * prog, 0.52

                for x, y in pts:
                    row.extend([f"{x:.4f}" if isinstance(x, float) else x, f"{y:.4f}" if isinstance(y, float) else y])
                row.extend([f"{bx:.4f}", f"{by:.4f}"])
                w.writerow(row)

    write_team_csv(home_path, "Home", home_jerseys, is_home=True)
    write_team_csv(away_path, "Away", away_jerseys, is_home=False)
    return target_dir
