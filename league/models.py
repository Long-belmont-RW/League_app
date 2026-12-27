from django.db import models

from django.core.exceptions import ValidationError
from django.db.models import Sum, Q, F, Case, When, IntegerField
from django.utils import timezone

from datetime import datetime, date, time, timedelta
from dateutil.relativedelta import relativedelta


#---Abstract Class---
class Personel(models.Model):
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    bio = models.TextField(max_length=250, null=True, blank=True)
    birth = models.DateField(null=True, blank=True)
    picture = models.ImageField(upload_to='personel_photos/', blank=True, null=True)
    is_active = models.BooleanField(verbose_name='active', default=True) #Identify an personel


    class Meta:
        abstract = True
    
    @property
    def age(self):
        if not self.birth:
            return None
        today = date.today()
        age = relativedelta(today, self.birth)
        return f"{age.years} years {age.months} months {age.days} days"

    def __str__(self):
        return f"{self.first_name} {self.last_name}"



# --- Constants ---
class SessionChoice(models.TextChoices):
    SPRING = "S", "Spring"
    FALL = "F", "Fall"

class CoachRoles(models.TextChoices):
    HEAD = "H", "Head Coach"
    ASSISTANT = "A", "Assistant Coach"

class MatchStatus(models.TextChoices):
    SCHEDULED = "SCH", "Scheduled"
    LIVE = "LIV", "Live"
    FINISHED = "FIN", "Finished"
    CANCELLED = "CAN", "Cancelled"


   

# --- League/Season Model ---
class League(models.Model):  
    year = models.IntegerField()
    session = models.CharField(max_length=1, choices=SessionChoice.choices)
    is_active = models.BooleanField(default=True)
    logo = models.ImageField(upload_to='league_logos/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Leagues"

    def __str__(self):
        return f"{self.session} - {self.year}"


# --- Team Model ---
class Team(models.Model):
    name = models.CharField(max_length=50)
    logo = models.ImageField(upload_to='team_logos/', null=True, blank=True)
    bio = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "Teams"
    
    def get_current_players(self, league):
        return Player.objects.filter(
            playerseasonparticipation__team=self,
            playerseasonparticipation__league=league,
            playerseasonparticipation__is_active=True
        )
    
 


    def __str__(self):
        return self.name


    def all_matches(self):
        return Match.objects.filter(
            models.Q(home_team=self) | models.Q(away_team=self)
        )


# --- Coach Model ---
class Coach(Personel):  
    role = models.CharField(max_length=1, choices=CoachRoles.choices, default=CoachRoles.ASSISTANT)


    class Meta:
        verbose_name_plural = "Coaches"

    def __str__(self):
        return f"{self.first_name} {self.last_name} - ({self.get_role_display()})"
    


# --- Player Model ---
class Player(Personel):
    POSITION_CHOICES = [
        ("GK", "Goalkeeper"),
        ("DF", "Defender"),
        ("MF", "Midfielder"),
        ("FW", "Forward"),
    ]

    position = models.CharField(max_length=2, choices=POSITION_CHOICES)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text="Market price for fantasy budget calculations")
    


# --- Match Model ---
class Match(models.Model):
    season = models.ForeignKey(League, on_delete=models.CASCADE)
    home_team = models.ForeignKey(Team, related_name='home_matches', on_delete=models.CASCADE)
    away_team = models.ForeignKey(Team, related_name='away_matches', on_delete=models.CASCADE)
    home_score = models.PositiveIntegerField(default=0)
    away_score = models.PositiveIntegerField(default=0)
    date = models.DateTimeField()
    match_day = models.PositiveIntegerField(null=True, blank=True, default=1)  # Optional field for match day
    status = models.CharField(max_length=3, choices=MatchStatus.choices, default=MatchStatus.SCHEDULED)

    actual_kickoff_time = models.DateTimeField(null=True, blank=True)  # Optional kickoff time, incase of timing issues

    class Meta:
        verbose_name_plural = "Matches"
        indexes = [
            models.Index(fields=['season']),
            models.Index(fields=['home_team', 'away_team']),
        ]

    
    def save(self, *args, **kwargs):
        """Override save method to check live status and update kickoff time."""
        
        try:
            old_instance = Match.objects.get(pk=self.pk)
        except Match.DoesNotExist:
            old_instance = None
        
       #Set kickoff time only when match status transitions to LIVE
        is_going_live = self.status == MatchStatus.LIVE and (old_instance is None or old_instance.status != MatchStatus.LIVE)

        if is_going_live and not self.actual_kickoff_time:
            self.actual_kickoff_time = timezone.now()
        
        super().save(*args, **kwargs)

    HALF_TIME_START = 45
    HALF_TIME_BREAK = 15
    FULL_TIME = 90
    MAX_STOPPAGE_SHOWN = 15

    def _get_playing_minutes(self):
        """Minutes played, not counting the half-time break. None unless live."""
        elapsed = self.get_raw_elapsed_minutes()
        if elapsed is None or elapsed <= self.HALF_TIME_START:
            return elapsed
        # The clock stands still at 45 during the break.
        return max(self.HALF_TIME_START, elapsed - self.HALF_TIME_BREAK)

    def get_current_minute(self):
        """
        Returns the current minute of the match (capped at 90) if the match is
        live, otherwise returns None. Accounts for a 15-minute half-time break.
        """
        minutes = self._get_playing_minutes()
        return None if minutes is None else min(self.FULL_TIME, minutes)

    @property
    def get_display_minute(self):
        """
        Returns a user-friendly string for displaying the match minute,
        handling half-time and extra time formatting.
        """
        minutes = self._get_playing_minutes()
        if minutes is None:
            return ""

        half_time_end = self.HALF_TIME_START + self.HALF_TIME_BREAK
        if self.HALF_TIME_START <= self.get_raw_elapsed_minutes() < half_time_end:
            return "HT"

        extra_time = minutes - self.FULL_TIME
        if extra_time > self.MAX_STOPPAGE_SHOWN:
            # Most likely nobody has marked the match as finished yet.
            return "90+'"
        if extra_time > 0:
            return f"90 + {extra_time}'"
        return f"{minutes}'"

    def get_raw_elapsed_minutes(self):
        """Helper to get total elapsed minutes without half-time adjustment."""
        if self.status != MatchStatus.LIVE:
            return None
        
        kickoff_time = self.actual_kickoff_time or self.date
        now = timezone.now()

        if kickoff_time > now:
            return 0
            
        elapsed_time = now - kickoff_time
        return int(elapsed_time.total_seconds() // 60)
        
        

        
    def get_winner(self):
        """Returns the winning team or None if it's a draw."""
        if self.home_score > self.away_score:
            return self.home_team
        elif self.away_score > self.home_score:
            return self.away_team
        return None
    
    def get_match_events(self):
        """Returns all PlayerStats related to this match."""
        return PlayerStats.objects.filter(match=self)

    def check_duplicates(self):
        """ prevents more than two matches between the same two teams in the same league"""
        #Run only when required data is available
        if not (self.home_team_id and self.away_team_id and self.season_id):
            return
        
        existing_matches = Match.objects.filter(
        season_id=self.season_id
        ).filter(
        Q(home_team_id=self.home_team_id, away_team_id=self.away_team_id) |
        Q(home_team_id=self.away_team_id, away_team=self.home_team_id)
        )

        #Prevents a team from playing two home games against thesame oponent
        home_matches = Match.objects.filter(
            season_id=self.season_id, 
            home_team_id=self.home_team_id,
            away_team_id=self.away_team_id
        )

        if self.pk:
            existing_matches = existing_matches.exclude(pk=self.pk)
            home_matches = home_matches.exclude(pk=self.pk)


        if existing_matches.count() >= 2:
            raise ValidationError("These teams already played each other twice in this league")
        
        if home_matches.exists():
            raise ValidationError(f"{self.home_team.name} has already hosted {self.away_team.name} in this league.")
    
    def check_active_status(self):     
        # Ensure both teams are active in the selected season
        if self.season_id and self.home_team_id and self.away_team_id:
            active_teams = set(TeamSeasonParticipation.objects.filter(
                league_id=self.season_id,  
                is_active=True
            ).values_list('team_id', flat=True))
            
            if self.home_team_id not in active_teams:  # Fixed: use _id instead of .id
                raise ValidationError(f"{self.home_team} is not active in this season")
            
            if self.away_team_id not in active_teams:  # Fixed: use _id instead of .id
                raise ValidationError(f"{self.away_team}is not active in this season")
            
            
     
    def clean(self):
        """Ensures a team doesn't play against itself"""
        
        # Safely compare team IDs
        if self.home_team_id and self.away_team_id:
            if self.home_team_id == self.away_team_id:
                raise ValidationError("Home team and away team must be different.")
                
        #Run helper methods
        self.check_duplicates()
     
        
    def __str__(self):
        return f"{self.home_team} vs {self.away_team} on {self.date.strftime('%Y-%m-%d')}"
    
   
    
#----Tracks players performance per season---
class PlayerSeasonParticipation(models.Model):
    player = models.ForeignKey(Player, on_delete=models.CASCADE)
    team = models.ForeignKey(Team, on_delete=models.CASCADE)
    league = models.ForeignKey(League, on_delete=models.CASCADE)

    matches_played = models.IntegerField(default=0)
    goals = models.IntegerField(default=0)
    assists = models.IntegerField(default=0)
    yellow_cards = models.IntegerField(default=0)
    red_cards = models.IntegerField(default=0)
    clean_sheets = models.IntegerField(default=0)  
    

    joined_at = models.DateField(auto_now_add=True)
    left_at = models.DateField(null=True, blank=True)
    is_captain = models.BooleanField(default=False)  # optional
    is_active = models.BooleanField(default=True) 

    def get_player_stats(self):
        """Return PlayerStats for this participation's player and league."""
        return PlayerStats.objects.filter(
            player=self.player,
            match__season=self.league
        )
    
    def update_totals(self):
        """Update aggregated stats from PlayerStats."""
        stats = self.get_player_stats().aggregate(
            total_goals=Sum('goals'),
            total_assists=Sum('assists'),
            total_yellow_cards=Sum('yellow_cards'),
            total_red_cards=Sum('red_cards')
        )
        # A player has one PlayerStats row for every match they were in the squad for.
        self.matches_played = self.get_player_stats().filter(
            match__status=MatchStatus.FINISHED
        ).count()
        self.goals = stats['total_goals'] or 0
        self.assists = stats['total_assists'] or 0
        self.yellow_cards = stats['total_yellow_cards'] or 0
        self.red_cards = stats['total_red_cards'] or 0
        self.save(update_fields=['matches_played', 'goals', 'assists', 'yellow_cards', 'red_cards'])

    class Meta:
        unique_together = ('player', 'team', 'league')
    
    def __str__(self):
        return f"{self.player} in {self.league}"

#---Tracks Coach performance per season---
class CoachSeasonParticipation(models.Model):
    coach = models.ForeignKey(Coach, on_delete=models.CASCADE)
    team = models.ForeignKey(Team, on_delete=models.CASCADE)
    league = models.ForeignKey(League, on_delete=models.CASCADE)
    joined_at = models.DateField(auto_now_add=True)
    left_at = models.DateField(null=True, blank=True)


    class Meta:
        unique_together = ['coach', 'team', 'league']
    
    def __str__(self):
        return f"{self.coach} with {self.team} in {self.league.session} ({self.league.year})"


#---Tracks Team performance per season---
class TeamSeasonParticipation(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE)
    league = models.ForeignKey(League, on_delete=models.CASCADE)

    points = models.IntegerField(default=0)
    goals_scored = models.IntegerField(default=0)
    goals_conceded = models.IntegerField(default=0)

    wins = models.IntegerField(default=0)
    losses = models.IntegerField(default=0)
    draws = models.IntegerField(default=0)
    matches_played = models.IntegerField(default=0)

    


    @property
    def goal_difference(self):
        return self.goals_scored - self.goals_conceded
    

    class Meta:
        unique_together = ["team", "league"]
        # League table order: points, then goal difference, then goals scored
        ordering = [
            '-points',
            (F('goals_scored') - F('goals_conceded')).desc(),
            '-goals_scored',
        ]
    
    
    def update_stats(self):
        """
        Recalculates all stats for this team participation record using
        efficient database aggregation.
        """
        team = self.team
        season = self.league

        # Aggregate stats from home matches
        home_matches = Match.objects.filter(
            season=season, home_team=team, status=MatchStatus.FINISHED
        ).aggregate(
            home_wins=Sum(Case(When(home_score__gt=F('away_score'), then=1), default=0, output_field=IntegerField())),
            home_draws=Sum(Case(When(home_score=F('away_score'), then=1), default=0, output_field=IntegerField())),
            home_losses=Sum(Case(When(home_score__lt=F('away_score'), then=1), default=0, output_field=IntegerField())),
            goals_scored=Sum('home_score', default=0),
            goals_conceded=Sum('away_score', default=0)
        )

        # Aggregate stats from away matches
        away_matches = Match.objects.filter(
            season=season, away_team=team, status=MatchStatus.FINISHED
        ).aggregate(
            away_wins=Sum(Case(When(away_score__gt=F('home_score'), then=1), default=0, output_field=IntegerField())),
            away_draws=Sum(Case(When(away_score=F('home_score'), then=1), default=0, output_field=IntegerField())),
            away_losses=Sum(Case(When(away_score__lt=F('home_score'), then=1), default=0, output_field=IntegerField())),
            goals_scored=Sum('away_score', default=0),
            goals_conceded=Sum('home_score', default=0)
        )

        # Combine and save the results
        self.wins = (home_matches['home_wins'] or 0) + (away_matches['away_wins'] or 0)
        self.draws = (home_matches['home_draws'] or 0) + (away_matches['away_draws'] or 0)
        self.losses = (home_matches['home_losses'] or 0) + (away_matches['away_losses'] or 0)
        self.goals_scored = (home_matches['goals_scored'] or 0) + (away_matches['goals_scored'] or 0)
        self.goals_conceded = (home_matches['goals_conceded'] or 0) + (away_matches['goals_conceded'] or 0)
        
        self.matches_played = self.wins + self.draws + self.losses
        self.points = (self.wins * 3) + self.draws
        
        self.save()
    
    def __str__(self):  
        return f"{self.team} in {self.league.session} ({self.league.year})"


    



# --- Player Stats Per Match ---
class PlayerStats(models.Model):
    match = models.ForeignKey(Match, on_delete=models.CASCADE)
    player = models.ForeignKey(Player, on_delete=models.CASCADE)
    goals = models.PositiveIntegerField(default=0, blank=True)
    assists = models.PositiveIntegerField(default=0, blank=True)
    yellow_cards = models.PositiveIntegerField(default=0, blank=True)
    red_cards = models.PositiveIntegerField(default=0, blank=True)

    class Meta:
        unique_together = ['match', 'player']
        indexes = [
            models.Index(fields=['match', 'player']),
        ]
        verbose_name_plural = "Player Stats"
    
    @property
    def player_participation(self):
        """Get the PlayerSeasonParticipation for this player in the match's league"""
        return PlayerSeasonParticipation.objects.filter(
            player=self.player,
            league=self.match.season,
            is_active=True
        ).first()
     
    def clean(self):
        # Ensure the player is part of the match's teams
        participation = self.player_participation
        if not participation:
            raise ValidationError(f"{self.player} is not part of any team in this match's league.")
        
        if self.match.season != participation.league:
            raise ValidationError("Match and player participation league mismatch.")
       
    def __str__(self):
        return f"{self.player} stats in {self.match}"


# --- Match Event Model ---
class MatchEvent(models.Model):
    EVENT_TYPE_CHOICES = [
        ("GOAL", "Goal"),
        ("ASSIST", "Assist"),
        ("YELLOW_CARD", "Yellow Card"),
        ("RED_CARD", "Red Card"),
        ("SUBSTITUTION", "Substitution"),
        ("COMMENTARY", "Commentary"),
    ]

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="events")
    player = models.ForeignKey(Player, on_delete=models.CASCADE, null=True, blank=True) # Can be null for general commentary
    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES)
    minute = models.PositiveIntegerField()
    commentary = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['minute']

    def __str__(self):
        if self.player:
            return f"{self.minute}' - {self.get_event_type_display()} for {self.player}"
        return f"{self.minute}' - {self.get_event_type_display()}"

class LineupPlayer(models.Model):
    """Intermediary model to link a Player to a Lineup with extra data."""
    lineup = models.ForeignKey('Lineup', on_delete=models.CASCADE)
    player = models.ForeignKey(Player, on_delete=models.CASCADE)
    is_starter = models.BooleanField(default=True, help_text="Is this player in the starting lineup?")
    position = models.PositiveIntegerField(default=0, help_text="The order of the player in the lineup (0-10 for starters)")
    
    class Meta:
        unique_together = ('lineup', 'player') # A player can only be in a lineup once
        ordering = ['-is_starter', 'position'] # Starters first, then by position

    def __str__(self):
        status = "Starter" if self.is_starter else "Substitute"
        return f"{self.player} ({status}) in {self.lineup.team.name} lineup"

# --- Lineup Model ---
class Lineup(models.Model):
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='lineups')
    team = models.ForeignKey(Team, on_delete=models.CASCADE)
    players = models.ManyToManyField(Player, through='LineupPlayer', related_name='lineups')
    formation = models.CharField(max_length=10, blank=True, null=True, default='4-4-2')

    def __str__(self):
        return f"Lineup for {self.match} - {self.team}"

    def get_starters(self):
        return self.lineupplayer_set.filter(is_starter=True).select_related('player')

    def get_substitutes(self):
        return self.lineupplayer_set.filter(is_starter=False).select_related('player')


# --- Team of the Week ---
class TeamOfTheWeekPlayer(models.Model):
    class Position(models.TextChoices):
        GOALKEEPER = 'GK', 'Goalkeeper'
        DEFENDER = 'DEF', 'Defender'
        MIDFIELDER = 'MID', 'Midfielder'
        FORWARD = 'FWD', 'Forward'

    team_of_the_week = models.ForeignKey('TeamOfTheWeek', on_delete=models.CASCADE)
    player = models.ForeignKey('Player', on_delete=models.CASCADE)
    position = models.CharField(
        max_length=3,
        choices=Position.choices,
        default=Position.DEFENDER
    )

    def __str__(self):
        return f"{self.player.first_name} {self.player.last_name} ({self.get_position_display()}) on {self.team_of_the_week}"

class TeamOfTheWeek(models.Model):
    league = models.ForeignKey('League', on_delete=models.CASCADE)
    week_number = models.IntegerField()
    players = models.ManyToManyField('Player', through=TeamOfTheWeekPlayer, related_name='teams_of_the_week')

    class Meta:
        unique_together = ('league', 'week_number')

    def __str__(self):
        return f"Team of the Week for {self.league} - Week {self.week_number}"