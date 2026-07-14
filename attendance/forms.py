from django import forms
from django.forms import formset_factory


class DailyAttendanceEntryForm(forms.Form):
    """One row of the bulk daily-entry screen: one employee's in/out time.

    Deliberately NOT a ModelForm — this form's `employee_id` is a plain
    hidden field carrying which Employee the row belongs to, and the view
    does the actual create/update/delete against Attendance so that
    leaving both times blank can mean "no entry today" (row deleted)
    rather than an empty Attendance row being force-created.
    """
    employee_id = forms.IntegerField(widget=forms.HiddenInput)
    actual_in = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={'type': 'time', 'class': 'time-input'}),
    )
    actual_out = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={'type': 'time', 'class': 'time-input'}),
    )

    def clean(self):
        cleaned = super().clean()
        actual_in = cleaned.get('actual_in')
        actual_out = cleaned.get('actual_out')
        if actual_in and actual_out and actual_out <= actual_in:
            # Same-clock-time-or-earlier out time almost always means an
            # overnight shift wasn't intended here, or a typo — Phase 0.3
            # decides how overnight shifts should really be modeled, but
            # for the plain daily-entry grid we flag it rather than
            # silently accepting a negative/zero duration (identical in/out
            # times included -- that's a zero-duration day, not a real
            # 24-hour shift, and is exactly as likely to be a mistake as a
            # negative one).
            self.add_error(
                'actual_out',
                "Out time is not after in time. If this is an overnight "
                "shift, enter it via the admin grid instead.",
            )
        return cleaned


DailyAttendanceEntryFormSet = formset_factory(DailyAttendanceEntryForm, extra=0)
