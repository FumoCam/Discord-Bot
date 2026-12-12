import discord

intents = discord.Intents.default()
intents.members = True  # Enable member intents

client = discord.Client(intents=intents)


@client.event
async def on_ready():
    print(f"Logged in as {client.user}!")
    guild = client.get_guild(
        949908659348049940
    )  # Replace YOUR_GUILD_ID with your server's ID
    role = discord.utils.get(
        guild.roles, name="User"
    )  # Replace ROLE_NAME with the role you want to assign

    if role:
        for member in guild.members:
            if not role in member.roles:
                await member.add_roles(role)
                print(f"Role {role.name} added to {member.display_name}")
    else:
        print("Role not found")


client.run("bot token")  # Replace YOUR_BOT_TOKEN with your bot's token
