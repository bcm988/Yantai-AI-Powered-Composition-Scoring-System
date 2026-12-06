import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean, pstdev


def metrics(reference: list[float], predicted: list[float]) -> dict:
    if not reference or len(reference) != len(predicted):
        raise ValueError("对照分数不能为空，且必须一一对应")
    if any(not math.isfinite(score) or not 0 <= score <= 60 for score in reference + predicted):
        raise ValueError("分数必须是0至60的有限数值")
    errors = [prediction - teacher for prediction, teacher in zip(predicted, reference)]
    teacher_mean, model_mean = mean(reference), mean(predicted)
    denominator = math.sqrt(sum((score - teacher_mean) ** 2 for score in reference) * sum((score - model_mean) ** 2 for score in predicted))
    correlation = sum((teacher - teacher_mean) * (prediction - model_mean) for teacher, prediction in zip(reference, predicted)) / denominator if denominator else None
    return {"count": len(errors), "bias": mean(errors), "mae": mean(abs(error) for error in errors), "within_2": mean(abs(error) <= 2 for error in errors), "teacher_std": pstdev(reference), "model_std": pstdev(predicted), "pearson": correlation}


def evaluate(path: Path) -> dict:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"sample_id", "teacher_score", "baseline_score", "v11_score"}.issubset(reader.fieldnames or []):
            raise ValueError("CSV必须包含sample_id,teacher_score,baseline_score,v11_score")
        rows = list(reader)
    identifiers = [row["sample_id"].strip() for row in rows]
    if any(not value for value in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ValueError("样本编号不能为空或重复")
    reference = [float(row["teacher_score"]) for row in rows]
    report = {}
    for column in ("baseline_score", "v11_score"):
        predicted = [float(row[column]) for row in rows]
        report[column] = metrics(reference, predicted)
        report[column]["by_teacher_band"] = {}
        for lower, upper in ((0, 29), (30, 35), (36, 41), (42, 47), (48, 53), (54, 60)):
            indices = [index for index, value in enumerate(reference) if lower <= value < upper + 1]
            if indices:
                report[column]["by_teacher_band"][f"{lower}-{upper}"] = metrics([reference[index] for index in indices], [predicted[index] for index in indices])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线比较同批教师标注作文的旧版与V1.1成绩，不联网、不改历史成绩")
    parser.add_argument("csv", type=Path)
    arguments = parser.parse_args()
    try:
        print(json.dumps(evaluate(arguments.csv), ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, KeyError) as error:
        parser.exit(2, f"输入错误：{error}\n")
