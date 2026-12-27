from django.core.management.base import BaseCommand, CommandError
from league.models import League, PlayerSeasonParticipation, TeamSeasonParticipation


class Command(BaseCommand):
    help = "Recalculates all statistics for all teams and players in the seasons of a given year"


    def add_arguments(self, parser):
        parser.add_argument('league_year', type=int, help='The league year')

    def handle(self, *args, **options):
        league_year = options['league_year']

        # A year can hold both a spring and a fall season
        leagues = League.objects.filter(year=league_year)
        if not leagues:
            raise CommandError(f'No league found for {league_year}.')

        for league in leagues:
            self.stdout.write(f'Recalculating stats for league: {league}....')

            teams = TeamSeasonParticipation.objects.filter(league=league)
            for participation in teams:
                participation.update_stats()

            players = PlayerSeasonParticipation.objects.filter(league=league)
            for participation in players:
                participation.update_totals()

            self.stdout.write(self.style.SUCCESS(
                f'Successfully recalculated stats for {len(teams)} teams and {len(players)} players in {league}.'
            ))
