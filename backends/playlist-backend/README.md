# JUGON Music & Mood API

This ASP.NET Core API backs JUGON's playlist and song management features. The static frontend uses its existing `/Playlists` and `/Songs` routes to organize music by mood and artist.

The project and solution retain the `MoodPlaylistManager` identifier for compatibility with existing developer tooling and data migrations; it is not a separate product.

Run the API from the repository root:

```powershell
dotnet run --project backends\playlist-backend\MoodPlaylistManager.csproj --launch-profile http
```

The API listens at `http://localhost:5028`. Swagger UI is available at `/swagger` in development.
