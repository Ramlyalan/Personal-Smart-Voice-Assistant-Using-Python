# assistant_perfect.py
# Hardened, full-featured assistant.
# Requirements:
# pip install cohere pygame pyttsx3 yt-dlp python-vlc pytube PyPDF2 open_meteo requests pywhatkit wikipedia Pillow

import speech_recognition as sr
import pyttsx3
import wikipedia
import requests
import cohere
from PIL import Image, ImageTk
from io import BytesIO
import webbrowser
import asyncio
import socket
import os
import random
import threading
import pywhatkit
import pygame
import tkinter as tk
from tkinter import ttk, scrolledtext, filedialog
from open_meteo import OpenMeteo
import PyPDF2
import vlc
from yt_dlp import YoutubeDL
import time
import re
import sys

# ======== CONFIG ========
COHERE_API_KEY = "your_api"   # keep secret
OPENWEATHER_API_KEY = ""    # optional
NEWSAPI_KEY = ""            # put NewsAPI.org key if you have (optional)
NEWSDATA_KEY = "your_api"  # your provided key (may be rate-limited)
CITY_NAME = "Ooty"
MUSIC_FOLDER = r"C:\Users\Music"   # <- set to your real folder

# ======== INIT ========
co = cohere.Client(COHERE_API_KEY)
engine = pyttsx3.init()
memory = []
assistant_active = False

# pygame mixer for offline
try:
    pygame.mixer.init()
except Exception as e:
    print("pygame mixer init failed:", e)

# VLC instance (may fail if VLC not installed)
try:
    vlc_instance = vlc.Instance()
except Exception as e:
    vlc_instance = None
    print("VLC instance creation failed (streaming may fallback to browser):", e)

vlc_player = None

# Music state
music_playing = False
music_paused = False
current_song_index = None
offline_playlist = []

# ======== GUI ========
root = tk.Tk()
root.title("Smart Assistant (Hardened)")
root.geometry("1000x700")
root.configure(bg="#f0f0f0")

style = ttk.Style()
style.theme_use('clam')

sidebar = tk.Frame(root, bg="#2c3e50", width=220)
sidebar.pack(side="left", fill="y")

toggle_theme_button = tk.Button(sidebar, text="Toggle Theme", bg="#34495e", fg="white")
toggle_theme_button.pack(pady=10, fill="x", padx=8)

music_status = tk.Label(sidebar, text="Music: Off", bg="#2c3e50", fg="white")
music_status.pack(pady=8, fill="x", padx=8)

music_progress = ttk.Progressbar(sidebar, orient="horizontal", length=180, mode="determinate")
music_progress.pack(pady=6, fill="x", padx=8)

tk.Button(sidebar, text="Open YouTube", command=lambda: webbrowser.open("https://youtube.com")).pack(fill="x", padx=8, pady=3)
tk.Button(sidebar, text="Open Gmail", command=lambda: webbrowser.open("https://mail.google.com")).pack(fill="x", padx=8, pady=3)
tk.Button(sidebar, text="Select PDF (path shown)", command=lambda: append_to_chat("Debug", filedialog.askopenfilename(title="Select PDF"))).pack(fill="x", padx=8, pady=3)

welcome_label = tk.Label(root, text="Welcome to AI Assistant", font=("Helvetica", 20), bg="#f0f0f0", fg="#2c3e50")
welcome_label.pack(pady=12)

def animate_welcome():
    colors = ["#2c3e50", "#2980b9", "#27ae60", "#8e44ad", "#e67e22"]
    def change_color(i=0):
        welcome_label.config(fg=colors[i])
        root.after(500, change_color, (i+1) % len(colors))
    change_color()
animate_welcome()

chat_display = scrolledtext.ScrolledText(root, font=("Arial", 12))
chat_display.pack(padx=10, pady=10, fill="both", expand=True)
chat_display.config(state='disabled')

image_canvas = tk.Label(root, bg="#ffffff")
image_canvas.pack(pady=4)

# ======= UTIL =======
def append_to_chat(role, message):
    chat_display.config(state='normal')
    chat_display.insert(tk.END, f"{role}: {message}\n")
    chat_display.see(tk.END)
    chat_display.config(state='disabled')

def speak_text(text):
    # speak only; caller should append to chat before calling to avoid duplicate
    try:
        if music_playing and not music_paused:
            pygame.mixer.music.set_volume(0.2)
    except Exception:
        pass
    try:
        engine.say(text)
        engine.runAndWait()
    except Exception as e:
        print("TTS error:", e)
    try:
        if music_playing and not music_paused:
            pygame.mixer.music.set_volume(1.0)
    except Exception:
        pass

def is_connected():
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=2)
        return True
    except:
        return False

# ======= PDF / waveform / calc =======
def waveform_animation():
    for i in range(8):
        bar = "".join("▮" if j <= i%4 else "▯" for j in range(8))
        append_to_chat("Waveform", bar)
        root.update()
        root.after(120)

def read_pdf_text(path):
    try:
        with open(path, 'rb') as f:
            reader = PyPDF2.PdfReader(f)
            texts = []
            for p in reader.pages:
                t = p.extract_text()
                if t: texts.append(t)
            return " ".join(texts) if texts else "No readable text."
    except Exception as e:
        return f"PDF read error: {e}"

def evaluate_expression(expression):
    try:
        expression = re.sub(r'[^0-9\+\-\*/\(\)\.\s]', '', expression)
        return f"The result is {eval(expression)}."
    except Exception:
        return "Could not evaluate expression."

# ======= Wikipedia & Cohere (robust) =======
def fetch_wikipedia_summary(query):
    try:
        return wikipedia.summary(query, sentences=2)
    except Exception:
        try:
            sr = wikipedia.search(query)
            if sr:
                return wikipedia.summary(sr[0], sentences=2)
        except Exception:
            pass
    return None

def fetch_cohere_response(prompt):
    # If offline -> wiki only
    if not is_connected():
        wiki = fetch_wikipedia_summary(prompt)
        return f"(Wikipedia) {wiki}" if wiki else "I'm offline and couldn't find an answer."

    model_candidates = ["command-r-plus-latest", "command-r", "command"]
    for model_name in model_candidates:
        try:
            # Try new style
            try:
                resp = co.chat(model=model_name, messages=[{"role":"user","content":prompt}])
                if hasattr(resp, "message") and resp.message:
                    content = getattr(resp.message, "content", None)
                    if content and len(content)>0:
                        first = content[0]
                        if hasattr(first, "text"): return first.text.strip()
                        if isinstance(first, dict) and "text" in first: return first["text"].strip()
                if hasattr(resp, "text") and resp.text: return resp.text.strip()
            except TypeError:
                pass
            # Try older style
            try:
                resp2 = co.chat(model=model_name, message=prompt)
                if hasattr(resp2, "text") and resp2.text: return resp2.text.strip()
                if hasattr(resp2, "message") and resp2.message:
                    m = resp2.message
                    if isinstance(m, str): return m.strip()
                    if hasattr(m, "content") and len(m.content)>0:
                        f = m.content[0]
                        if hasattr(f, "text"): return f.text.strip()
                        if isinstance(f, dict) and "text" in f: return f["text"].strip()
            except Exception:
                pass
        except Exception:
            pass

    # fallback to wiki
    wiki = fetch_wikipedia_summary(prompt)
    return f"(Wikipedia) {wiki}" if wiki else "Sorry — couldn't fetch an AI response."

# ======= Images & news =======
def show_image_in_browser(query):
    url = f"https://duckduckgo.com/?q={requests.utils.quote(query)}&iar=images&iax=images&ia=images"
    webbrowser.open(url)
    return f"Opened image search for: {query}"

def show_random_image_inline():
    try:
        r = requests.get("https://source.unsplash.com/random/600x400", timeout=8)
        img = Image.open(BytesIO(r.content))
        img.thumbnail((600,400))
        tk_img = ImageTk.PhotoImage(img)
        image_canvas.config(image=tk_img)
        image_canvas.image = tk_img
        memory.append(('image','unsplash'))
        return "Displayed a random image."
    except Exception as e:
        return f"Could not show image: {e}"

def fetch_news():
    # Try NewsAPI.org first (if key)
    try:
        if NEWSAPI_KEY:
            url = f"https://newsapi.org/v2/top-headlines?country=in&apiKey={NEWSAPI_KEY}"
            r = requests.get(url, timeout=8)
            data = r.json()
            if data.get("status")=="ok":
                heads = [a.get("title") for a in data.get("articles",[])[:6] if a.get("title")]
                for h in heads: append_to_chat("News", h)
                memory.append(('News', heads))
                return "Displayed top headlines (NewsAPI)."
        # Try newsdata.io (if key)
        if NEWSDATA_KEY:
            url2 = f"https://newsdata.io/api/1/news?apikey={NEWSDATA_KEY}&country=in"
            r2 = requests.get(url2, timeout=8)
            d2 = r2.json()
            if 'results' in d2:
                heads = [it.get('title') for it in d2['results'][:6] if it.get('title')]
                for h in heads: append_to_chat("News", h)
                memory.append(('News', heads))
                return "Displayed top headlines (newsdata.io)."
        # Fallback: Google News RSS
        rss = f"https://news.google.com/rss/search?q={requests.utils.quote('latest news India')}&hl=en-IN&gl=IN&ceid=IN:en"
        r3 = requests.get(rss, timeout=8)
        if r3.status_code==200:
            import xml.etree.ElementTree as ET
            root_xml = ET.fromstring(r3.content)
            items = root_xml.findall('.//item')[:6]
            heads = [it.find('title').text for it in items if it.find('title') is not None]
            for h in heads: append_to_chat("News", h)
            memory.append(('News', heads))
            return "Displayed top headlines (Google News RSS)."
        return "No news sources returned results."
    except Exception as e:
        return f"News fetch error: {e}"

# ======= Weather =======
def fetch_weather_sync():
    try:
        if OPENWEATHER_API_KEY:
            url = f"http://api.openweathermap.org/data/2.5/weather?q={requests.utils.quote(CITY_NAME)}&appid={OPENWEATHER_API_KEY}&units=metric"
            r = requests.get(url, timeout=8)
            data = r.json()
            if r.status_code == 200:
                temp = data["main"]["temp"]
                desc = data["weather"][0]["description"]
                wind = data["wind"].get("speed","N/A")
                return f"{CITY_NAME}: {temp}°C, {desc}, wind {wind} m/s."
            else:
                return f"Weather API error: {data.get('message', r.status_code)}"
        # fallback OpenMeteo
        client = OpenMeteo()
        forecast = asyncio.run(client.forecast(latitude=11.409, longitude=76.693, current_weather=True))
        temp = forecast.current_weather.temperature
        wind = getattr(forecast.current_weather, "wind_speed", "N/A")
        return f"{CITY_NAME}: {temp}°C, wind {wind} km/h."
    except Exception as e:
        return f"Weather error: {e}"

# ======= MUSIC CONTROL (robust) =======
def update_music_progress():
    while pygame.mixer.music.get_busy():
        try:
            current = pygame.mixer.music.get_pos() / 1000.0
            music_progress["value"] = (current % 100)
            root.update_idletasks()
            time.sleep(0.2)
        except Exception:
            break
    music_progress["value"] = 0

def load_offline_playlist():
    global offline_playlist
    try:
        if not os.path.isdir(MUSIC_FOLDER):
            append_to_chat("Assistant","Offline music folder missing: " + MUSIC_FOLDER)
            offline_playlist = []
            return
        files = [f for f in os.listdir(MUSIC_FOLDER) if f.lower().endswith((".mp3",".wav"))]
        offline_playlist = [os.path.join(MUSIC_FOLDER, f) for f in files]
    except Exception:
        offline_playlist = []

def play_offline(index=None):
    global music_playing, music_paused, current_song_index
    load_offline_playlist()
    if not offline_playlist:
        return "No offline music found. Check MUSIC_FOLDER path."
    if index is None:
        if current_song_index is None:
            current_song_index = random.randrange(len(offline_playlist))
    else:
        current_song_index = index % len(offline_playlist)
    try:
        pygame.mixer.music.load(offline_playlist[current_song_index])
        pygame.mixer.music.play()
        music_status.config(text=f"Playing (Offline): {os.path.basename(offline_playlist[current_song_index])}")
        music_playing = True
        music_paused = False
        threading.Thread(target=update_music_progress, daemon=True).start()
        return f"Playing offline: {os.path.basename(offline_playlist[current_song_index])}"
    except Exception as e:
        return f"Offline play error: {e}"

def pause_offline():
    global music_paused
    if music_playing and not music_paused:
        pygame.mixer.music.pause()
        music_paused = True
        return "Paused offline music."
    return "No offline music to pause."

def resume_offline():
    global music_paused
    if music_paused:
        pygame.mixer.music.unpause()
        music_paused = False
        return "Resumed offline music."
    return "No offline music paused."

def stop_offline():
    global music_playing, music_paused, current_song_index
    if music_playing:
        pygame.mixer.music.stop()
        music_playing = False
        music_paused = False
        current_song_index = None
        return "Stopped offline music."
    return "No offline music to stop."

def next_offline():
    global current_song_index
    load_offline_playlist()
    if not offline_playlist:
        return "No offline songs."
    if current_song_index is None:
        current_song_index = 0
    else:
        current_song_index = (current_song_index + 1) % len(offline_playlist)
    return play_offline(current_song_index)

# Online streaming: try VLC streaming; if fails open YouTube in browser (reliable)
def play_online_stream(song_name="Shape of You"):
    global vlc_player, music_playing, music_paused
    try:
        ydl_opts = {'format': 'bestaudio/best', 'quiet': True, 'default_search': 'ytsearch1'}
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(song_name, download=False)
            if isinstance(info, dict) and "entries" in info and info["entries"]:
                info = info["entries"][0]
            url = info.get('url') or info.get('webpage_url')
            title = info.get('title', song_name)
        # If VLC available, try to stream
        if vlc_instance:
            def stream_worker():
                global vlc_player, music_playing, music_paused
                try:
                    vlc_player = vlc_instance.media_player_new()
                    media = vlc_instance.media_new(url)
                    vlc_player.set_media(media)
                    vlc_player.play()
                    music_status.config(text=f"Playing (Online): {title}")
                    music_playing = True
                    music_paused = False
                except Exception as e:
                    append_to_chat("Assistant", f"VLC stream failed: {e}")
            threading.Thread(target=stream_worker, daemon=True).start()
            return f"Streaming via VLC: {title}"
        else:
            # fallback: open youtube page
            web_url = info.get('webpage_url') or f"https://www.youtube.com/results?search_query={requests.utils.quote(song_name)}"
            webbrowser.open(web_url)
            return f"Opened YouTube for: {title}"
    except Exception as e:
        # final fallback: open youtube search in browser
        try:
            webbrowser.open(f"https://www.youtube.com/results?search_query={requests.utils.quote(song_name)}")
            return f"Opened YouTube search for: {song_name}"
        except Exception as ee:
            return f"Online music error: {e} / {ee}"

def pause_online():
    try:
        if vlc_player and vlc_player.is_playing():
            vlc_player.pause()
            return "Paused online stream."
    except Exception:
        pass
    return "No online stream to pause."

def resume_online():
    try:
        if vlc_player:
            vlc_player.play()
            return "Resumed online stream."
    except Exception:
        pass
    return "No online stream to resume."

def stop_online():
    try:
        if vlc_player:
            vlc_player.stop()
            return "Stopped online stream."
    except Exception:
        pass
    return "No online stream to stop."

# Unified controls
def play_music_unified(song_name=None):
    if is_connected() and song_name:
        return play_online_stream(song_name)
    if is_connected() and not song_name:
        # open YouTube homepage or play default via stream
        return play_online_stream("Shape of You")
    return play_offline()

def pause_music_unified():
    # prefer online pause
    if vlc_player:
        return pause_online()
    return pause_offline()

def resume_music_unified():
    if vlc_player:
        return resume_online()
    return resume_offline()

def stop_music_unified():
    r = stop_online()
    r2 = stop_offline()
    # pick a helpful message
    if "Stopped" in r: return r
    if "Stopped" in r2: return r2
    return r if r else r2

def next_music_unified():
    if vlc_player:
        stop_online()
        return play_offline()
    return next_offline()

# ======= Theme toggle =======
def toggle_theme():
    cur = root.cget("bg")
    new_bg = "#1e1e1e" if cur == "#f0f0f0" else "#f0f0f0"
    new_fg = "white" if new_bg=="#1e1e1e" else "black"
    root.configure(bg=new_bg)
    sidebar.configure(bg="#2c3e50")
    music_status.configure(bg="#2c3e50", fg="white")
    chat_display.configure(bg=new_bg, fg=new_fg, insertbackground=new_fg)
toggle_theme_button.config(command=toggle_theme)

# ======= Listening loop =======
def listen_loop():
    global assistant_active
    recognizer = sr.Recognizer()
    wake_word = "hey buddy"
    stop_word = "end"

    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=1)
        while True:
            try:
                audio = recognizer.listen(source, timeout=8, phrase_time_limit=8)
                try:
                    query = recognizer.recognize_google(audio).lower()
                except sr.UnknownValueError:
                    continue
                except sr.RequestError:
                    append_to_chat("Assistant", "Speech recognition service unavailable.")
                    speak_text("Speech recognition service unavailable.")
                    continue

                print("You said:", query)

                # Wake / Stop
                if wake_word in query:
                    assistant_active = True
                    append_to_chat("Assistant", "I'm listening now.")
                    speak_text("I am listening. What would you like to know?")
                    continue
                if stop_word in query:
                    assistant_active = False
                    append_to_chat("Assistant", "Stopped listening.")
                    speak_text("Goodbye!")
                    continue

                # No-wake quick commands
                if "open youtube" in query:
                    webbrowser.open("https://youtube.com"); append_to_chat("Assistant","Opening YouTube"); speak_text("Opening YouTube"); continue
                if "open gmail" in query:
                    webbrowser.open("https://mail.google.com"); append_to_chat("Assistant","Opening Gmail"); speak_text("Opening Gmail"); continue
                if "open google classroom" in query or "open gcr" in query:
                    webbrowser.open("https://classroom.google.com"); append_to_chat("Assistant","Opening Google Classroom"); speak_text("Opening Google Classroom"); continue
                if "open google" in query:
                    webbrowser.open("https://google.com"); append_to_chat("Assistant","Opening Google"); speak_text("Opening Google"); continue

                # if assistant is active
                if assistant_active:
                    append_to_chat("You", query)

                    if "weather" in query:
                        w = fetch_weather_sync()
                        append_to_chat("Assistant", w)
                        speak_text(w)
                        continue

                    if "news" in query:
                        res = fetch_news()
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "play music" in query:
                        # parse song name
                        song = query.replace("play music", "").strip()
                        append_to_chat("Assistant", "Processing music request...")
                        res = play_music_unified(song if song else None)
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "pause music" in query:
                        res = pause_music_unified()
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "resume music" in query or "resume" in query:
                        res = resume_music_unified()
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "stop music" in query or "stop playing" in query:
                        res = stop_music_unified()
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "next song" in query or "next music" in query:
                        res = next_music_unified()
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "read pdf" in query:
                        append_to_chat("Assistant", "Please provide the full file path of the PDF (speak now).")
                        speak_text("Please say the full file path.")
                        try:
                            audio2 = recognizer.listen(source, timeout=10, phrase_time_limit=8)
                            path = recognizer.recognize_google(audio2)
                            txt = read_pdf_text(path)
                            append_to_chat("Assistant", txt[:800])
                            speak_text(txt[:300])
                        except Exception:
                            append_to_chat("Assistant", "Failed to capture PDF path.")
                            speak_text("I couldn't capture that path.")
                        continue

                    if "calculate" in query:
                        expr = query.replace("calculate", "").strip()
                        res = evaluate_expression(expr)
                        append_to_chat("Assistant", res)
                        speak_text(res)
                        continue

                    if "show me images of" in query:
                        q = query.replace("show me images of","").strip()
                        append_to_chat("Assistant", show_image_in_browser(q))
                        inline = show_random_image_inline()
                        append_to_chat("Assistant", inline)
                        speak_text(f"Showing images for {q}")
                        continue

                    if "what did i ask before" in query:
                        ans = recall_memory() if memory else "I don't remember yet."
                        append_to_chat("Assistant", ans)
                        speak_text(ans)
                        continue

                    # default: Cohere -> fallback
                    ai = fetch_cohere_response(query)
                    append_to_chat("Assistant", ai)
                    speak_text(ai)
                    memory.append((query, ai))

            except Exception as e:
                print("Listen loop error:", e)
                append_to_chat("Error", str(e))

# Memory recall helper
def recall_memory():
    if not memory: return "No memory yet."
    return " | ".join([f"Q:{m[0]} A:{(m[1][:80] + '...') if len(str(m[1]))>80 else m[1]}" for m in memory[-6:]])

# Start assistant
threading.Thread(target=listen_loop, daemon=True).start()
root.mainloop()