import statistics


def analyze(result):
    """Mean, median, sample standard deviation, min and max of the successful readings."""
    values = [m.current_amps for m in result.measurements]

    if not values:
        return {"mean": None, "median": None, "std_dev": None, "min": None, "max": None}

    return {
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "std_dev": statistics.stdev(values) if len(values) > 1 else None,
        "min": min(values),
        "max": max(values),
    }
