from django.test import TestCase
from django.contrib.auth import get_user_model
from datetime import date, timedelta, datetime
from django.urls import reverse
from django.utils import timezone

from league.models import Team, League as RealLeague, Player, Match, PlayerStats
from .models import (
    FantasyLeague,
    FantasyTeam,
    FantasyPlayer,
    FantasyMatchWeek,
    FantasyPlayerStats,
    FantasyLeaderboard,
)
from .services import FantasyScoringService, example_scoring_rules


class FantasyCoreTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="u1", email="u1@example.com", password="pass")

        self.real_league = RealLeague.objects.create(year=2025, session='F')
        self.team_a = Team.objects.create(name="Team A")
        self.team_b = Team.objects.create(name="Team B")

        self.player_fw = Player.objects.create(first_name="John", last_name="Striker", position="FW", price=10)
        self.player_mf = Player.objects.create(first_name="Mike", last_name="Mid", position="MF", price=9)

        # Minimal fantasy league
        self.fantasy_league = FantasyLeague.objects.create(
            name="Test Fantasy", scoring_rules=example_scoring_rules(), start_date=date.today(), end_date=date.today() + timedelta(days=30),
            max_team_size=15, budget_cap=100, transfer_limit=1, max_per_real_team=3,
        )
        self.week1 = FantasyMatchWeek.objects.create(
            fantasy_league=self.fantasy_league, index=1, name="Week 1", start_date=date.today(), end_date=date.today() + timedelta(days=7),
            deadline_at=date.today(),
        )

        self.fteam = FantasyTeam.objects.create(name="Team U1", user=self.user, fantasy_league=self.fantasy_league, balance=100)

    def test_team_creation_and_add_player(self):
        FantasyPlayer.objects.create(fantasy_team=self.fteam, player=self.player_fw, price_at_purchase=10, active_from=self.fantasy_league.start_date)
        self.assertEqual(self.fteam.fantasy_players.filter(active_to__isnull=True).count(), 1)

    def test_points_calculation_and_leaderboard(self):
        # Create a match and player stats
        match = Match.objects.create(season=self.real_league, home_team=self.team_a, away_team=self.team_b, date=date.today())
        PlayerStats.objects.create(match=match, player=self.player_fw, goals=1, assists=1)

        FantasyPlayer.objects.create(fantasy_team=self.fteam, player=self.player_fw, price_at_purchase=10, active_from=self.fantasy_league.start_date)

        service = FantasyScoringService(self.fantasy_league)
        self.week1.matches.add(match)
        service.calculate_week(self.week1)

        # Check player stats and leaderboard
        fps = FantasyPlayerStats.objects.filter(fantasy_match_week=self.week1).first()
        self.assertIsNotNone(fps)
        lb_overall = FantasyLeaderboard.objects.filter(fantasy_team=self.fteam, is_overall=True).first()
        self.assertIsNotNone(lb_overall)
        self.assertGreaterEqual(lb_overall.cumulative_points, 1)

    def test_transfer_limit_and_deadline(self):
        # Set week deadline to past
        self.week1.deadline_at = timezone.now() - timedelta(days=1)
        self.week1.save(update_fields=["deadline_at"])

        # Create team and try to add player via form
        from .forms import AddFantasyPlayerForm
        form = AddFantasyPlayerForm({"player_id": self.player_mf.id}, fantasy_team=self.fteam)
        self.assertFalse(form.is_valid())
        self.assertIn("Deadline passed", str(form.errors))

    def test_set_captain(self):
        # Create active fantasy player
        fp = FantasyPlayer.objects.create(
            fantasy_team=self.fteam,
            player=self.player_fw,
            price_at_purchase=10,
            active_from=self.fantasy_league.start_date,
        )
        # Ensure deadline allows change
        self.week1.deadline_at = timezone.now() + timedelta(days=1)
        self.week1.save(update_fields=["deadline_at"])
        from .forms import SetCaptainForm
        form = SetCaptainForm({"fantasy_player_id": fp.id}, fantasy_team=self.fteam)
        self.assertTrue(form.is_valid())
        form.save()
        fp.refresh_from_db()
        self.assertTrue(fp.is_captain)


class FantasyScoringRegressionTests(TestCase):
    """Totals, ranks and squad changes must stay correct across weeks and leagues."""

    def setUp(self):
        self.today = timezone.now().date()
        self.real_league = RealLeague.objects.create(year=2025, session='F')
        self.team_a = Team.objects.create(name="Team A")
        self.team_b = Team.objects.create(name="Team B")
        # One goal by a forward is worth 4 points.
        self.player = Player.objects.create(first_name="John", last_name="Striker", position="FW", price=10)

        self.league, self.fteam = self._league_with_team("One")
        self.last_week = self._week(self.league, 1, start=-10)
        self.this_week = self._week(self.league, 2, start=-3)
        self.next_week = self._week(self.league, 3, start=4)

    def _league_with_team(self, name):
        league = FantasyLeague.objects.create(
            name=name, start_date=self.today - timedelta(days=30), end_date=self.today + timedelta(days=60),
            budget_cap=100, transfer_limit=5,
        )
        user = get_user_model().objects.create_user(email=f"{name}@example.com", password="pass")
        return league, FantasyTeam.objects.create(name=name, user=user, fantasy_league=league, balance=100)

    def _week(self, league, index, start):
        """A seven-day week, starting `start` days from today, in which the player scores once."""
        start_date = self.today + timedelta(days=start)
        week = FantasyMatchWeek.objects.create(
            fantasy_league=league, index=index, name=f"Week {index}",
            start_date=start_date, end_date=start_date + timedelta(days=6),
            deadline_at=timezone.now() + timedelta(days=1),
        )
        match = Match.objects.create(
            season=self.real_league, home_team=self.team_a, away_team=self.team_b, date=timezone.now()
        )
        PlayerStats.objects.create(match=match, player=self.player, goals=1)
        week.matches.add(match)
        return week

    def _own_player(self, team):
        return FantasyPlayer.objects.create(
            fantasy_team=team, player=self.player, price_at_purchase=10,
            active_from=team.fantasy_league.start_date,
        )

    def _overall(self, team):
        return FantasyLeaderboard.objects.get(fantasy_team=team, is_overall=True)

    def _weekly(self, team, week):
        return FantasyLeaderboard.objects.get(fantasy_team=team, fantasy_match_week=week)

    def _calculate(self, *weeks):
        for week in weeks:
            FantasyScoringService(week.fantasy_league).calculate_week(week)

    def test_recalculating_a_week_does_not_inflate_totals(self):
        self._own_player(self.fteam)
        self._calculate(self.last_week, self.last_week, self.last_week)
        self.assertEqual(self._overall(self.fteam).cumulative_points, 4)

    def test_correcting_an_earlier_week_updates_later_totals(self):
        self._own_player(self.fteam)
        self._calculate(self.last_week, self.this_week)
        self.assertEqual(self._overall(self.fteam).cumulative_points, 8)

        PlayerStats.objects.filter(match__fantasy_match_weeks=self.last_week).update(goals=2)
        self._calculate(self.last_week)

        self.assertEqual(self._weekly(self.fteam, self.last_week).cumulative_points, 8)
        self.assertEqual(self._weekly(self.fteam, self.this_week).cumulative_points, 12)
        self.assertEqual(self._overall(self.fteam).cumulative_points, 12)

    def test_overall_rank_only_counts_teams_in_the_same_league(self):
        self._own_player(self.fteam)
        self._calculate(self.this_week)

        other_league, other_team = self._league_with_team("Two")
        self._calculate(self._week(other_league, 1, start=-3))

        self.assertEqual(self._overall(other_team).rank, 1)
        self.assertEqual(self._overall(self.fteam).rank, 1)

    def test_sold_player_keeps_past_points_but_stops_scoring(self):
        from .forms import RemoveFantasyPlayerForm
        fp = self._own_player(self.fteam)
        form = RemoveFantasyPlayerForm({"fantasy_player_id": fp.id}, fantasy_team=self.fteam)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self._calculate(self.last_week, self.this_week, self.next_week)

        self.assertEqual(self._weekly(self.fteam, self.last_week).points_week, 4)
        self.assertEqual(self._weekly(self.fteam, self.this_week).points_week, 0)
        self.assertEqual(self._weekly(self.fteam, self.next_week).points_week, 0)

    def test_new_player_does_not_score_for_weeks_before_purchase(self):
        from .forms import AddFantasyPlayerForm
        form = AddFantasyPlayerForm({"player_id": self.player.id}, fantasy_team=self.fteam)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self._calculate(self.last_week, self.this_week)

        self.assertEqual(self._weekly(self.fteam, self.last_week).points_week, 0)
        self.assertEqual(self._weekly(self.fteam, self.this_week).points_week, 4)

    def test_selling_after_the_deadline_shows_an_error(self):
        fp = self._own_player(self.fteam)
        self.this_week.deadline_at = timezone.now() - timedelta(hours=1)
        self.this_week.save()
        self.client.force_login(self.fteam.user)

        response = self.client.post(
            reverse("fantasy:my_team", args=[self.league.id]),
            {"remove_player": "1", "fantasy_player_id": fp.id},
        )

        self.assertContains(response, "Deadline passed")
        fp.refresh_from_db()
        self.assertIsNone(fp.active_to)
