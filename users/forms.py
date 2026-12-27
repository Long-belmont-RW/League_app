from django import forms
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm
from django.contrib.auth import authenticate, password_validation
from league.models import Coach, Player, Team, League, TeamSeasonParticipation
from .models import User, UserProfile  # Assuming User extends AbstractUser

class EmailAuthenticationForm(AuthenticationForm):
    username = forms.EmailField(
        widget=forms.EmailInput(attrs={'placeholder': 'Enter your email'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].label = 'Email'


class UserRegistrationForm(forms.ModelForm):
    """Public sign-up. Always creates a fan account.

    Coaches and players join through an invitation, or are created by an admin
    or coach, so the role is deliberately not a field here.
    """
    password = forms.CharField(widget=forms.PasswordInput)
    password2 = forms.CharField(label='Confirm password', widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ('username', 'email', 'birth', 'gender')

    def clean_password2(self):
        # 'password' is missing from cleaned_data when it was left blank.
        password = self.cleaned_data.get('password')
        password2 = self.cleaned_data['password2']
        if password and password != password2:
            raise forms.ValidationError('Passwords don\'t match.')
        return password2

    def _post_clean(self):
        super()._post_clean()
        # Runs after self.instance is populated, so the password can also be
        # compared with the username and email.
        password = self.cleaned_data.get('password')
        if password:
            try:
                password_validation.validate_password(password, self.instance)
            except forms.ValidationError as error:
                self.add_error('password', error)

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("Email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        if commit:
            user.save()
        return user

class InvitationRegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = ('username', 'email', 'birth', 'gender')

    def clean_email(self):
        email = self.cleaned_data.get('email')
        # In the context of an invitation, the user shouldn't exist with this email.
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("A user with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data['email']
        # The role will be set in the view from the invitation object.
        if commit:
            user.save()
        return user

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Improve UX: use date picker for birth
        if 'birth' in self.fields:
            try:
                self.fields['birth'].widget.input_type = 'date'
            except Exception:
                pass


class CustomUserCreationForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ('username', 'email', 'role')

    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save()
        return user


class UserProfileCompletionForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['birth', 'gender']
        widgets = {
            'birth': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['birth'].required = True
        self.fields['gender'].required = True
        # Accept common input formats while displaying as YYYY-MM-DD
        self.fields['birth'].input_formats = ['%Y-%m-%d', '%d/%m/%Y', '%m/%d/%Y']


class UserAccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['username', 'email', 'first_name', 'last_name', 'birth', 'gender']
        widgets = {
            'birth': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Accept common input formats while displaying as YYYY-MM-DD
        self.fields['birth'].input_formats = ['%Y-%m-%d', '%d/%m/%Y', '%m/%d/%Y']

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email and User.objects.filter(email=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A user with this email already exists.")
        return email


class UserProfileForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ['bio', 'image', 'favorite_teams']
        widgets = {
            'bio': forms.Textarea(attrs={'rows': 4}),
            'favorite_teams': forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Order teams for nicer UX and make selection optional
        self.fields['favorite_teams'].queryset = Team.objects.all().order_by('name')
        self.fields['favorite_teams'].required = False


class PlayerCreationForm(forms.ModelForm):
    position = forms.ChoiceField(choices=Player.POSITION_CHOICES, required=True)
    
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'birth', 'gender']
        widgets = {
            'birth': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].required = True
        self.fields['last_name'].required = True
        self.fields['email'].required = True


    def clean_email(self):
        email = self.cleaned_data.get('email')
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("A user with this email already exists.")
        return email


class PlayerBulkUploadForm(forms.Form):
    team = forms.ModelChoiceField(queryset=Team.objects.all())
    league = forms.ModelChoiceField(queryset=League.objects.all())
    file = forms.FileField(
        help_text="CSV with headers: first_name,last_name,email,position (GK|DF|MF|FW)",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv"}),
    )

    def clean(self):
        cleaned = super().clean()
        team = cleaned.get('team')
        league = cleaned.get('league')
        if team and league and not TeamSeasonParticipation.objects.filter(team=team, league=league).exists():
            self.add_error('team', f"{team.name} is not active in {league}.")
        return cleaned
