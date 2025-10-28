import discord
from discord.ext import commands
import yt_dlp as youtube_dl
import asyncio
from collections import deque
import datetime

# Bot setup
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
bot = commands.Bot(command_prefix='!', intents=intents)

# YouTube download options
ytdl_format_options = {
    'format': 'bestaudio/best',
    'outtmpl': '%(extractor)s-%(id)s-%(title)s.%(ext)s',
    'restrictfilenames': True,
    'noplaylist': True,
    'nocheckcertificate': True,
    'ignoreerrors': False,
    'logtostderr': False,
    'quiet': True,
    'no_warnings': True,
    'default_search': 'auto',
    'source_address': '0.0.0.0',
}

ffmpeg_options = {
    'options': '-vn',
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5'
}

ytdl = youtube_dl.YoutubeDL(ytdl_format_options)

class YTDLSource(discord.PCMVolumeTransformer):
    def __init__(self, source, *, data, volume=0.5):
        super().__init__(source, volume)
        self.data = data
        self.title = data.get('title')
        self.url = data.get('url')
        self.duration = data.get('duration')
        self.thumbnail = data.get('thumbnail')
        self.uploader = data.get('uploader')
        self.webpage_url = data.get('webpage_url')

    @classmethod
    async def from_url(cls, url, *, loop=None, stream=False):
        loop = loop or asyncio.get_event_loop()
        data = await loop.run_in_executor(None, lambda: ytdl.extract_info(url, download=not stream))

        if 'entries' in data:
            data = data['entries'][0]

        filename = data['url'] if stream else ytdl.prepare_filename(data)
        return cls(discord.FFmpegPCMAudio(filename, **ffmpeg_options), data=data)

    def format_duration(self):
        if self.duration:
            return str(datetime.timedelta(seconds=self.duration))
        return "Unknown"

# Queue system
class MusicQueue:
    def __init__(self):
        self.queues = {}
        self.now_playing = {}

    def get_queue(self, guild_id):
        if guild_id not in self.queues:
            self.queues[guild_id] = deque()
        return self.queues[guild_id]

    def add(self, guild_id, song):
        queue = self.get_queue(guild_id)
        queue.append(song)

    def pop(self, guild_id):
        queue = self.get_queue(guild_id)
        if queue:
            return queue.popleft()
        return None

    def clear(self, guild_id):
        if guild_id in self.queues:
            self.queues[guild_id].clear()
        if guild_id in self.now_playing:
            del self.now_playing[guild_id]

    def is_empty(self, guild_id):
        return len(self.get_queue(guild_id)) == 0

    def set_now_playing(self, guild_id, song):
        self.now_playing[guild_id] = song

    def get_now_playing(self, guild_id):
        return self.now_playing.get(guild_id)

music_queue = MusicQueue()

def create_embed(title, description, color=discord.Color.blue(), thumbnail=None, footer=None):
    """Create a clean, simple embed"""
    embed = discord.Embed(
        title=title,
        description=description,
        color=color
    )
    
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    if footer:
        embed.set_footer(text=footer)
    
    return embed

@bot.event
async def on_ready():
    print(f'🎵 {bot.user} is online and ready!')
    print(f'📊 Connected to {len(bot.guilds)} server(s)')
    await bot.change_presence(activity=discord.Activity(
        type=discord.ActivityType.listening, 
        name="!help | Music"
    ))

@bot.command(name='join', help='Bot joins your voice channel')
async def join(ctx):
    if not ctx.author.voice:
        embed = create_embed(
            "❌ Not in Voice Channel",
            "Join a voice channel first!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    channel = ctx.author.voice.channel
    if ctx.voice_client is not None:
        await ctx.voice_client.move_to(channel)
    else:
        await channel.connect()
    
    embed = create_embed(
        "✅ Joined",
        f"**{channel.name}**",
        color=discord.Color.green()
    )
    await ctx.send(embed=embed)

@bot.command(name='leave', help='Bot leaves the voice channel')
async def leave(ctx):
    if ctx.voice_client:
        music_queue.clear(ctx.guild.id)
        await ctx.voice_client.disconnect()
        
        embed = create_embed(
            "👋 Left Voice Channel",
            "Queue cleared",
            color=discord.Color.orange()
        )
        await ctx.send(embed=embed)
    else:
        embed = create_embed(
            "❌ Not Connected",
            "I'm not in a voice channel!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)

@bot.command(name='play', aliases=['p'], help='Play music from YouTube')
async def play(ctx, *, url):
    if not ctx.author.voice:
        embed = create_embed(
            "❌ Join Voice First",
            "You need to be in a voice channel!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return

    if ctx.voice_client is None:
        await ctx.author.voice.channel.connect()

    async with ctx.typing():
        try:
            player = await YTDLSource.from_url(url, loop=bot.loop, stream=True)
            
            if ctx.voice_client.is_playing():
                music_queue.add(ctx.guild.id, (url, player))
                
                duration = player.format_duration()
                position = len(music_queue.get_queue(ctx.guild.id))
                
                embed = discord.Embed(
                    title="➕ Added to Queue",
                    description=f"**{player.title}**\n`{duration}` • Position #{position}",
                    color=0x5865F2
                )
                if player.thumbnail:
                    embed.set_thumbnail(url=player.thumbnail)
                
                await ctx.send(embed=embed)
            else:
                music_queue.set_now_playing(ctx.guild.id, player)
                ctx.voice_client.play(player, after=lambda e: asyncio.run_coroutine_threadsafe(play_next(ctx), bot.loop))
                
                duration = player.format_duration()
                channel = player.uploader or "Unknown"
                
                embed = discord.Embed(
                    title="🎵 Now Playing",
                    description=f"**{player.title}**\n`{duration}` • {channel}",
                    color=0x5865F2
                )
                if player.thumbnail:
                    embed.set_thumbnail(url=player.thumbnail)
                
                await ctx.send(embed=embed)
        except Exception as e:
            embed = create_embed(
                "❌ Error",
                "Couldn't play that song",
                color=discord.Color.red()
            )
            await ctx.send(embed=embed)

async def play_next(ctx):
    if music_queue.is_empty(ctx.guild.id):
        music_queue.set_now_playing(ctx.guild.id, None)
        return
    
    url, player = music_queue.pop(ctx.guild.id)
    try:
        new_player = await YTDLSource.from_url(url, loop=bot.loop, stream=True)
        music_queue.set_now_playing(ctx.guild.id, new_player)
        ctx.voice_client.play(new_player, after=lambda e: asyncio.run_coroutine_threadsafe(play_next(ctx), bot.loop))
        
        duration = new_player.format_duration()
        channel = new_player.uploader or "Unknown"
        
        embed = discord.Embed(
            title="🎵 Now Playing",
            description=f"**{new_player.title}**\n`{duration}` • {channel}",
            color=0x5865F2
        )
        if new_player.thumbnail:
            embed.set_thumbnail(url=new_player.thumbnail)
        
        await ctx.send(embed=embed)
    except Exception as e:
        pass

@bot.command(name='pause', help='Pause the current song')
async def pause(ctx):
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.pause()
        embed = create_embed("⏸️ Paused", "Music paused", color=0xFAA61A)
        await ctx.send(embed=embed)
    else:
        embed = create_embed("❌ Nothing Playing", "No music to pause!", color=discord.Color.red())
        await ctx.send(embed=embed)

@bot.command(name='resume', help='Resume the paused song')
async def resume(ctx):
    if ctx.voice_client and ctx.voice_client.is_paused():
        ctx.voice_client.resume()
        embed = create_embed("▶️ Resumed", "Music resumed", color=0x57F287)
        await ctx.send(embed=embed)
    else:
        embed = create_embed("❌ Nothing Paused", "No music to resume!", color=discord.Color.red())
        await ctx.send(embed=embed)

@bot.command(name='skip', aliases=['s'], help='Skip the current song')
async def skip(ctx):
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.stop()
        embed = create_embed("⏭️ Skipped", "Playing next song", color=0x5865F2)
        await ctx.send(embed=embed)
    else:
        embed = create_embed("❌ Nothing Playing", "No music to skip!", color=discord.Color.red())
        await ctx.send(embed=embed)

@bot.command(name='stop', help='Stop playing and clear queue')
async def stop(ctx):
    if ctx.voice_client:
        music_queue.clear(ctx.guild.id)
        ctx.voice_client.stop()
        embed = create_embed("⏹️ Stopped", "Queue cleared", color=discord.Color.red())
        await ctx.send(embed=embed)
    else:
        embed = create_embed("❌ Nothing Playing", "I'm not playing anything!", color=discord.Color.red())
        await ctx.send(embed=embed)

@bot.command(name='queue', aliases=['q'], help='Show the current queue')
async def show_queue(ctx):
    queue = music_queue.get_queue(ctx.guild.id)
    now_playing = music_queue.get_now_playing(ctx.guild.id)
    
    if not queue and not now_playing:
        embed = create_embed("📝 Queue Empty", "Use `!play` to add songs", color=0x5865F2)
        await ctx.send(embed=embed)
        return
    
    embed = discord.Embed(title="📝 Music Queue", color=0x5865F2)
    
    if now_playing:
        duration = now_playing.format_duration()
        embed.add_field(
            name="▶️ Now Playing",
            value=f"**{now_playing.title}**\n`{duration}`",
            inline=False
        )
    
    if queue:
        queue_text = ""
        for i, (url, player) in enumerate(list(queue)[:5], 1):
            duration = player.format_duration()
            queue_text += f"`{i}.` {player.title} • `{duration}`\n"
        
        if len(queue) > 5:
            queue_text += f"\n*...and {len(queue) - 5} more*"
        
        embed.add_field(
            name=f"⏭️ Up Next ({len(queue)} songs)",
            value=queue_text,
            inline=False
        )
    
    await ctx.send(embed=embed)

@bot.command(name='nowplaying', aliases=['np'], help='Show current song')
async def now_playing(ctx):
    now_playing = music_queue.get_now_playing(ctx.guild.id)
    
    if not now_playing:
        embed = create_embed("❌ Nothing Playing", "No song is currently playing", color=discord.Color.red())
        await ctx.send(embed=embed)
        return
    
    duration = now_playing.format_duration()
    channel = now_playing.uploader or "Unknown"
    
    embed = discord.Embed(
        title="🎵 Now Playing",
        description=f"**{now_playing.title}**\n`{duration}` • {channel}",
        color=0x5865F2
    )
    if now_playing.thumbnail:
        embed.set_thumbnail(url=now_playing.thumbnail)
    
    await ctx.send(embed=embed)

@bot.command(name='volume', aliases=['vol'], help='Change volume (0-100)')
async def volume(ctx, vol: int):
    if not ctx.voice_client:
        embed = create_embed(
            "❌ Error",
            "I'm not in a voice channel!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)
        return
    
    if 0 <= vol <= 100:
        ctx.voice_client.source.volume = vol / 100
        embed = create_embed(
            "🔊 Volume Changed",
            f"Volume set to **{vol}%**",
            color=discord.Color.green(),
            footer=f"Requested by {ctx.author.display_name}"
        )
        await ctx.send(embed=embed)
    else:
        embed = create_embed(
            "❌ Error",
            "Volume must be between 0 and 100!",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)

@bot.command(name='clear', help='Clear the queue')
async def clear_queue(ctx):
    music_queue.get_queue(ctx.guild.id).clear()
    embed = create_embed(
        "🗑️ Queue Cleared",
        "All songs removed from queue",
        color=discord.Color.orange(),
        footer=f"Requested by {ctx.author.display_name}"
    )
    await ctx.send(embed=embed)

# Run the bot
if __name__ == "__main__":
    TOKEN = 'MTA3NjExODQxNTY3NDIwMDEyNA.G3WziB.zHEIpjHX0VF9jInRaqfF_g8ZJ46bzAtIcidrhU'
    bot.run(TOKEN)