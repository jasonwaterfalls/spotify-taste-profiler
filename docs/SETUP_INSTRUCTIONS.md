# Spotify Data Extractor - Setup Guide

## What You'll Get
After running this script, you'll have 5 files with your Spotify data:
1. `spotify_playlists.csv` - All your playlists
2. `spotify_all_tracks.csv` - Every song from every playlist
3. `spotify_top_tracks_with_features.csv` - Your top 50 tracks with technical audio data
4. `spotify_recently_played.csv` - Last 50 songs you played
5. `spotify_data_complete.json` - Everything combined (best for AI platforms)

## Step 1: Get Spotify API Credentials (5 minutes)

1. Go to: https://developer.spotify.com/dashboard
2. Click "Log in" and use your Spotify account
3. Click "Create app"
4. Fill in the form:
   - **App name:** "My Music Data Extractor" (or anything)
   - **App description:** "Personal data extraction"
   - **Redirect URI:** `http://localhost:8888/callback` (IMPORTANT: Copy this exactly)
   - Check the box agreeing to terms
   - Click "Save"
5. On your new app page, you'll see:
   - **Client ID** (looks like: 1a2b3c4d5e6f7g8h9i0j)
   - Click "Show Client Secret" to reveal **Client Secret**
6. **KEEP THESE PRIVATE** - Don't share them with anyone

## Step 2: Install Python (if you don't have it)

### On Mac:
1. Open Terminal (search for "Terminal" in Spotlight)
2. Type: `python3 --version`
3. If you see a version number, you're good. If not:
   - Install from: https://www.python.org/downloads/
   - Download and run the installer

### On Windows:
1. Go to: https://www.python.org/downloads/
2. Download Python (click the big yellow button)
3. **IMPORTANT:** Check "Add Python to PATH" during installation
4. Complete the installation

## Step 3: Install Required Package

Open Terminal (Mac) or Command Prompt (Windows) and type:

```bash
pip install requests
```

Press Enter. Wait for it to finish.

## Step 4: Edit the Script

1. Open `spotify_data_extractor.py` in any text editor (Notepad, TextEdit, etc.)
2. Find these lines near the top:
   ```python
   CLIENT_ID = "YOUR_CLIENT_ID_HERE"
   CLIENT_SECRET = "YOUR_CLIENT_SECRET_HERE"
   ```
3. Replace with your actual credentials (keep the quotes):
   ```python
   CLIENT_ID = "1a2b3c4d5e6f7g8h9i0j"
   CLIENT_SECRET = "your_actual_secret_here"
   ```
4. Save the file

## Step 5: Run the Script

### On Mac:
1. Open Terminal
2. Navigate to where you saved the script:
   ```bash
   cd ~/Downloads
   ```
   (or wherever you saved it)
3. Run:
   ```bash
   python3 spotify_data_extractor.py
   ```

### On Windows:
1. Open Command Prompt
2. Navigate to where you saved the script:
   ```cmd
   cd C:\Users\YourName\Downloads
   ```
3. Run:
   ```cmd
   python spotify_data_extractor.py
   ```

## What Happens Next

1. Your browser will open asking you to authorize the app
2. Click "Agree" or "Accept"
3. You'll see a success message
4. Return to your terminal - the script is now downloading your data
5. Wait 30 seconds to a few minutes depending on how many playlists you have
6. You'll see checkmarks as files are created

## Your Data Files

All files will be in the same folder as the script. You can now:
- Upload `spotify_data_complete.json` to any AI platform
- Open the CSV files in Excel/Google Sheets to browse your data
- Use these files as "knowledge bases" for your AI agents

## Audio Features Explained

The technical metrics in `spotify_top_tracks_with_features.csv`:

- **Danceability** (0-1): How suitable for dancing
- **Energy** (0-1): Intensity and activity
- **Valence** (0-1): Musical positivity (0=sad, 1=happy)
- **Acousticness** (0-1): Likelihood the track is acoustic
- **Instrumentalness** (0-1): Likelihood there are no vocals
- **Speechiness** (0-1): Presence of spoken words
- **Tempo**: Beats per minute
- **Loudness**: Overall volume in decibels
- **Key**: Musical key (0=C, 1=C#, etc.)

These are what you'd use for technical prompts like "high-energy electronic with moderate danceability"

## Troubleshooting

**"Module not found" error:**
- Run: `pip install requests` or `pip3 install requests`

**"Python not found" error:**
- Make sure Python is installed and added to PATH

**Authentication fails:**
- Double-check your Client ID and Secret
- Make sure Redirect URI is exactly: `http://localhost:8888/callback`

**No data returned:**
- Make sure you have Spotify playlists and listening history
- Try running the script again (sometimes API is slow)

## Next Steps

Feed the JSON file to Gemini, Copilot, Claude, and Grok with a prompt like:

"This is my Spotify listening data. Analyze my music taste and generate a creative prompt I can use with Spotify's AI playlist generator. The prompt should blend technical audio features (energy, valence, etc.) with emotional/genre descriptors to capture my unique taste."

Then compare which AI gives you the best playlist prompt!
