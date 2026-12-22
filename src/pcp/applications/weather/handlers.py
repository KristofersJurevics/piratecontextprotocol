def get_weather(city):
    """Deterministic sample data. Replace this function with your own data source."""
    seed = sum(map(ord, city.casefold()))
    return {
        "city": city,
        "temperature": f"{seed % 25} °C",
        "humidity": f"{40 + seed % 50}%",
        "forecast": ("Sunny", "Overcast", "Rain")[seed % 3],
    }
